import "jsr:@supabase/functions-js@2/edge-runtime.d.ts";
import { createClient } from "npm:@supabase/supabase-js@2";
import {
  authorizeCaller,
  endpointState,
  externalEndpointUsable,
  interpretClaim,
  ledgerAction,
  MAX_ATTEMPTS,
  orderAction,
  pick,
  productIdOf,
  retryDelaySeconds,
} from "./actions.ts";

const SUPABASE_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SERVICE_ROLE_KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
const WORKER_SECRET = Deno.env.get("ALFAEQ_AUTOMATION_WORKER_SECRET") ?? "";
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

Deno.serve(async (req: Request) => {
  if (req.method !== "POST") return Response.json({ ok: false, error: "method_not_allowed" }, { status: 405 });
  if (!SUPABASE_URL || !SERVICE_ROLE_KEY) return Response.json({ ok: false, error: "server_configuration_missing" }, { status: 500 });

  const admin = createClient(SUPABASE_URL, SERVICE_ROLE_KEY, { auth: { autoRefreshToken: false, persistSession: false } });

  // The endpoint row describes the optional external relay. It is read here and
  // nowhere else: a missing, disabled or unreachable relay must not stop the
  // built-in actions, which are the actual work.
  const { data: endpoint, error: endpointError } = await admin.from("automation_endpoints")
    .select("endpoint_url,shared_secret,enabled").eq("id", "n8n").maybeSingle();

  if (endpointError) return Response.json({ ok: false, error: "endpoint_lookup_failed", detail: endpointError.message }, { status: 500 });

  const state = endpointState(endpoint);
  const relayUsable = externalEndpointUsable(endpoint);

  // Authorization is unchanged: the database trigger and the control plane both
  // authenticate with the endpoint secret. That secret is a credential, not a
  // configuration flag, so requiring it does not tie the actions to the relay.
  const caller = authorizeCaller({
    presentedWorkerSecret: req.headers.get("x-alfaeq-worker-secret") ?? "",
    presentedEndpointSecret: req.headers.get("x-alfaeq-automation-secret") ?? "",
    workerSecret: WORKER_SECRET,
    endpointSecret: String(endpoint?.shared_secret ?? ""),
  });
  if (!caller) return Response.json({ ok: false, error: "unauthorized", endpointState: state }, { status: 401 });

  const body = await req.json().catch(() => ({}));
  const requestedLimit = Number(body?.limit ?? 5);
  const limit = Number.isFinite(requestedLimit) ? Math.min(5, Math.max(1, Math.floor(requestedLimit))) : 5;
  const includeLegacy = body?.includeLegacy === true;

  // Only called when the relay is configured and its host answered the probe.
  const send = async (payload: Record<string, unknown>) => {
    if (!relayUsable) return { ok: false, status: 0, text: "relay_not_configured" };
    const response = await fetch(endpoint!.endpoint_url!, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-alfaeq-automation-secret": endpoint!.shared_secret!,
      },
      body: JSON.stringify(payload),
    });
    const responseText = await response.text();
    return { ok: response.ok, status: response.status, text: responseText };
  };

  // Built-in actions. The external endpoint used to be the only consumer and it is gone, so
  // each event type runs a small handler here. Handlers are idempotent by event id: the claim
  // above guarantees a single worker owns the row, and re-running one only rewrites the same
  // state. Returning skipped (not failed) keeps an event that has nothing to do out of the
  // retry loop.
  //
  // Payload extraction lives in actions.ts and is covered by actions.test.ts, which asserts
  // against the shapes the migrations actually write. `aggregateId` is the order id in
  // order.created; the envelope's own `id` is the event id and must never be used for it.
  const runAction = async (eventType: string, data: Record<string, unknown>, eventId: string): Promise<{ action: string; result: Record<string, unknown> }> => {
    const storeId = pick(data, "store_id", "storeId");
    const threadId = pick(data, "thread_id", "threadId");
    const uid = pick(data, "user_id", "userId", "uid", "sender_id", "owner_id");
    const table = pick(data, "table");

    // The claim stops two workers owning one row, but not one worker running the
    // same row twice: a crash after the audit write and before the status update
    // lets reap_stale_automation_inbox() hand the row back, and the retry would
    // append a second audit row for the same event. Keying on the event id makes
    // the write idempotent across retries.
    const alreadyAudited = async (action: string): Promise<boolean> => {
      const { data: rows, error } = await admin.from("audit_logs")
        .select("id,details").eq("action", action).eq("details->>event_id", eventId).limit(1);
      if (error) throw new Error(`audit_lookup_failed: ${error.message}`);
      return (rows?.length ?? 0) > 0;
    };

    const order = orderAction(eventType, data, eventId);
    if (order) {
      if (order.result.skipped) return order;
      const details = order.result.audit as Record<string, unknown>;
      if (await alreadyAudited(String(details.action))) {
        const { audit: _audit, ...result } = order.result;
        return { action: order.action, result: { ...result, duplicate: true } };
      }
      const { error } = await admin.from("audit_logs").insert({
        action: String(details.action), result: "success", source: "automation-worker",
        details: { ...details, event_id: eventId },
      });
      if (error) throw new Error(`audit_insert_failed: ${error.message}`);
      const { audit: _audit, ...result } = order.result;
      return { action: order.action, result };
    }

    const ledger = ledgerAction(eventType, data);
    if (ledger) {
      if (ledger.result.skipped) return ledger;
      if (await alreadyAudited("automation.wallet_ledger")) {
        return { action: ledger.action, result: { ...ledger.result, duplicate: true } };
      }
      const { error } = await admin.from("audit_logs").insert({
        action: "automation.wallet_ledger", result: "success", source: "automation-worker",
        target_uid: String(ledger.result.ledgerUid),
        details: {
          amount: ledger.result.amount, entry_id: ledger.result.entryId,
          entry_type: ledger.result.entryType, event_id: eventId,
        },
      });
      if (error) throw new Error(`audit_insert_failed: ${error.message}`);
      return ledger;
    }

    switch (eventType) {
      case "product.created":
      case "product.updated": {
        const productId = productIdOf(data, eventId);
        if (!productId) return { action: "product.sync", result: { ok: true, skipped: "no_product_id" } };
        // Real work, not a no-op: keep the denormalised search fields aligned with the row the
        // event describes, and flag products whose stock or price is unusable so the catalogue
        // does not advertise something nobody can buy.
        const { data: product, error: readError } = await admin.from("products")
          .select("id,store_id,owner_id,section_id,name,price,stock,status,metadata")
          .eq("id", productId).maybeSingle();
        if (readError) throw new Error(`product_read_failed: ${readError.message}`);
        if (!product) return { action: "product.sync", result: { ok: true, skipped: "product_not_found", productId } };

        const price = Number(product.price ?? 0);
        const stock = Number(product.stock ?? 0);
        const issues: string[] = [];
        if (!product.name || String(product.name).trim() === "") issues.push("missing_name");
        if (!Number.isFinite(price) || price <= 0) issues.push("invalid_price");
        if (!Number.isFinite(stock) || stock < 0) issues.push("invalid_stock");
        if (!product.store_id) issues.push("missing_store");

        if (issues.length) {
          const metadata = { ...(product.metadata ?? {}), automation_issues: issues, automation_checked_at: new Date().toISOString() };
          const { error: writeError } = await admin.from("products").update({ metadata }).eq("id", productId);
          if (writeError) throw new Error(`product_flag_failed: ${writeError.message}`);
          return { action: "product.sync", result: { ok: true, productId, flagged: issues } };
        }
        return { action: "product.sync", result: { ok: true, productId, healthy: true } };
      }

      case "chat_message.created":
      case "chat_thread.created":
      case "chat_member.created":
      case "chat_member.updated":
      case "chat_member.deleted":
      case "chat_thread.deleted": {
        if (!threadId) return { action: "chat.track", result: { ok: true, skipped: "no_thread_id" } };
        return { action: "chat.track", result: { ok: true, threadId } };
      }

      case "store.created":
      case "store.updated": {
        if (!storeId) return { action: "store.track", result: { ok: true, skipped: "no_store_id" } };
        const { data: store } = await admin.from("stores").select("id,status,owner_id").eq("id", storeId).maybeSingle();
        return { action: "store.track", result: { ok: true, storeId, status: store?.status ?? null } };
      }

      default:
        if (!uid && !storeId && !threadId) {
          return { action: "record_only", result: { ok: true, skipped: "no_action_defined", table } };
        }
        return { action: "record_only", result: { ok: true, eventType, table } };
    }
  };

  let processed = 0, failed = 0, claimed = 0;
  const errors: Array<{ eventId: string; status?: number; detail: string }> = [];

  // Probe the external endpoint once per invocation instead of once per event: a dead host
  // used to cost a round trip per event and drove every event to its attempt cap. When the
  // relay is not configured there is nothing to probe and nothing to wait for.
  const probeEndpoint = async (): Promise<boolean> => {
    if (!relayUsable) return false;
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 4000);
      const response = await fetch(endpoint!.endpoint_url!, {
        method: "POST",
        headers: { "content-type": "application/json", "x-alfaeq-automation-secret": endpoint!.shared_secret! },
        body: JSON.stringify({ probe: true }),
        signal: controller.signal,
      });
      clearTimeout(timer);
      return response.ok;
    } catch {
      return false;
    }
  };
  const EXTERNAL_ENDPOINT_REACHABLE = await probeEndpoint();

  // New durable ingress path.
  const { data: inboxRows, error: inboxError } = await admin.from("automation_event_inbox")
    .select("*").eq("status", "received").lte("available_at", new Date().toISOString()).lt("attempts", MAX_ATTEMPTS)
    .order("available_at", { ascending: true }).order("received_at", { ascending: true }).limit(Math.ceil(limit / 2));

  if (inboxError) return Response.json({ ok: false, error: "inbox_select_failed", detail: inboxError.message }, { status: 500 });

  for (const event of inboxRows ?? []) {
    const nextAttempt = (Number(event.attempts) || 0) + 1;
    const { data: claimedRows, error: claimError } = await admin.from("automation_event_inbox")
      .update({ status: "processing", attempts: nextAttempt, last_error: null, processing_at: new Date().toISOString() })
      .eq("id", event.id).eq("status", "received").select("id");

    const claim = interpretClaim(claimError, claimedRows);
    if (!claim.ok) continue;
    claimed++;

    const payload = {
      eventId: String(event.event_id),
      source: event.source,
      version: event.version,
      eventType: event.event_type,
      occurredAt: event.occurred_at,
      data: event.data ?? {},
      payload: event.data ?? {},
      attempt: nextAttempt,
    };

    try {
      // The built-in action is the real work. The external endpoint is an optional extra: it
      // is only called when reachable, and its failure never fails the event.
      const { action, result } = await runAction(
        String(event.event_type),
        (event.data ?? {}) as Record<string, unknown>,
        String(event.event_id),
      );
      let external: { ok: boolean; status?: number; text?: string } = { ok: false };
      if (EXTERNAL_ENDPOINT_REACHABLE) {
        try { external = await send(payload); } catch { external = { ok: false }; }
      }
      await admin.from("automation_event_inbox").update({
        status: "processed", processed_at: new Date().toISOString(), last_error: null, processing_at: null,
        action, action_result: { ...result, external: external.ok ? "delivered" : "skipped" },
      }).eq("id", event.id);
      processed++;
    } catch (error) {
      const delay = retryDelaySeconds(nextAttempt);
      await admin.from("automation_event_inbox").update({
        status: nextAttempt >= MAX_ATTEMPTS ? "failed" : "received",
        available_at: new Date(Date.now() + delay * 1000).toISOString(),
        last_error: String(error).slice(0, 2000),
        processing_at: null,
      }).eq("id", event.id);
      failed++;
      errors.push({ eventId: String(event.event_id), detail: String(error).slice(0, 1000) });
    }
  }

  // Legacy queue remains supported so existing events can drain safely.
  let legacyRows: Array<Record<string, unknown>> = [];
  let legacyError: { message: string } | null = null;
  if (includeLegacy) {
    const legacyResult = await admin.from("automation_events").select("*")
      .eq("status", "pending").lte("available_at", new Date().toISOString())
      .lt("attempts", MAX_ATTEMPTS).not("event_type", "in", "('test.ping','system.test','system.automation_drain_kick')")
      .order("id", { ascending: true }).limit(Math.max(0, limit - claimed));
    legacyRows = legacyResult.data ?? [];
    legacyError = legacyResult.error;
  }

  if (legacyError) return Response.json({ ok: false, error: "legacy_select_failed", detail: legacyError.message }, { status: 500 });

  for (const event of legacyRows ?? []) {
    const nextAttempt = (Number(event.attempts) || 0) + 1;
    const { data: claimedRows, error: claimError } = await admin.from("automation_events")
      .update({ status: "processing", attempts: nextAttempt, last_error: null })
      .eq("id", event.id).eq("status", "pending").select("id");

    const claim = interpretClaim(claimError, claimedRows);
    if (!claim.ok) continue;
    claimed++;

    const payload = {
      eventId: String(event.id),
      eventType: event.event_type,
      occurredAt: event.created_at,
      aggregateType: event.aggregate_type,
      aggregateId: event.aggregate_id,
      data: event.payload ?? {},
      payload: event.payload ?? {},
      attempt: nextAttempt,
    };

    try {
      // Same rule as the inbox path: the built-in action is the work, the dead external
      // endpoint is never allowed to fail the event.
      const { action, result } = await runAction(
        String(event.event_type),
        (event.payload ?? {}) as Record<string, unknown>,
        String(event.id),
      );
      let external: { ok: boolean } = { ok: false };
      if (EXTERNAL_ENDPOINT_REACHABLE) {
        try { external = await send(payload); } catch { external = { ok: false }; }
      }
      await admin.from("automation_events").update({
        status: "processed", processed_at: new Date().toISOString(), last_error: null,
        action, action_result: { ...result, external: external.ok ? "delivered" : "skipped" },
      }).eq("id", event.id);
      processed++;
    } catch (error) {
      failed++;
      errors.push({ eventId: String(event.id), detail: String(error).slice(0, 1000) });
      const delay = retryDelaySeconds(nextAttempt);
      await admin.from("automation_events").update({
        status: nextAttempt >= MAX_ATTEMPTS ? "failed" : "pending",
        available_at: new Date(Date.now() + delay * 1000).toISOString(),
        last_error: String(error).slice(0, 2000),
      }).eq("id", event.id);
    }
  }

  if (claimed === 0) await sleep(50);
  return Response.json({
    ok: failed === 0,
    workerId: caller.workerId,
    endpointState: state,
    relayReachable: EXTERNAL_ENDPOINT_REACHABLE,
    candidates: (inboxRows?.length ?? 0) + (legacyRows?.length ?? 0),
    claimed,
    processed,
    failed,
    errors: errors.slice(0, 3),
  }, { status: failed === 0 ? 200 : 502 });
});
