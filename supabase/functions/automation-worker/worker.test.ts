// Runs the real worker handler against an in-memory stand-in for Supabase and
// for the relay. Nothing is mocked inside the worker: it receives a fetch
// implementation and exercises its own code path end to end.
//
// The stand-in speaks the small slice of PostgREST the worker uses
// (select/update on one table, insert into audit_logs, maybeSingle) so the four
// n8n states, the claim races, retries and idempotency are observable.

import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, "index.ts"), "utf8")
  .replace(/^import "jsr:.*$/m, "")
  .replace(/^import \{ createClient \} from "npm:.*$/m, "")
  .replace(/^import \{$/m, "import {")
  .replace(/^\} from "\.\/actions\.ts";$/m, '} from "./actions.ts";');

const probePath = join(here, ".worker-probe.ts");
writeFileSync(probePath, `const createClient = (...args: any[]) => (globalThis as any).__createClient(...args);\n` + source);

let handler: ((req: Request) => Promise<Response>) | undefined;
const env = { SUPABASE_URL: "http://supabase.test", SUPABASE_SERVICE_ROLE_KEY: "service-key", ALFAEQ_AUTOMATION_WORKER_SECRET: "worker-secret" };
(globalThis as any).Deno = {
  env: { get: (key: string) => (env as any)[key] ?? "" },
  serve: (h: (req: Request) => Promise<Response>) => { handler = h; },
};

await import(probePath);

// ---------------------------------------------------------------------------
// In-memory PostgREST
// ---------------------------------------------------------------------------

type Row = Record<string, any>;

class Store {
  inbox: Row[] = [];
  legacy: Row[] = [];
  audit: Row[] = [];
  endpoint: Row | null = null;
  auditFailure = false;
  updates: Array<{ table: string; patch: Row; filter: Row }> = [];
  // Every rpc name the worker invoked, so a regression back to a bare insert
  // (which cannot be atomic) fails a test instead of passing quietly.
  rpcCalls: string[] = [];
  directAuditInserts = 0;
}

function matches(row: Row, filter: Row): boolean {
  return Object.entries(filter).every(([key, value]) => String(row[key]) === String(value));
}

// `details->>event_id` is how the worker asks "was this event already recorded".
// Resolve the JSON path so the duplicate check is exercised, not stubbed.
function valueAt(row: Row, key: string): unknown {
  if (!key.includes("->>")) return row[key];
  return key.split("->>").reduce<any>((node, part) => (node == null ? undefined : node[part]), row);
}

function makeClient(store: Store) {
  const table = (name: string) => {
    const rows = (): Row[] =>
      name === "automation_event_inbox" ? store.inbox
      : name === "automation_events" ? store.legacy
      : name === "audit_logs" ? store.audit
      : [];
    let filter: Row = {};
    let patch: Row = {};
    let mode: "select" | "update" | "insert" | null = null;
    let limitCount: number | null = null;
    let inserted: Row | null = null;

    const builder: any = {
      select() { if (!mode) mode = "select"; return builder; },
      update(p: Row) { mode = "update"; patch = p; return builder; },
      insert(row: Row) { mode = "insert"; inserted = row; return builder; },
      eq(k: string, v: unknown) { filter[k] = v; return builder; },
      lte(k: string, v: unknown) { filter[k] = `<=${v}`; return builder; },
      lt(k: string, v: unknown) { filter[k] = `<${v}`; return builder; },
      not() { return builder; },
      order() { return builder; },
      limit(n: number) { limitCount = n; return builder; },
      maybeSingle() { return builder; },
      then(resolve: (v: any) => void) {
        let data: any = null;
        let error: any = null;

        if (mode === "select") {
          data = rows().filter((row) =>
            Object.entries(filter).every(([k, v]) => {
              const raw = String(v);
              if (raw.startsWith("<=")) return new Date(row[k]).getTime() <= new Date(raw.slice(2)).getTime();
              if (raw.startsWith("<")) return Number(row[k]) < Number(raw.slice(1));
              return String(valueAt(row, k)) === raw;
            }),
          );
          if (limitCount !== null) data = data.slice(0, limitCount);
        } else if (mode === "update") {
          const hit = rows().filter((row) => matches(row, filter));
          if (hit.length) Object.assign(hit[0], patch);
          store.updates.push({ table: name, patch, filter });
          data = hit.map((row) => ({ id: row.id }));
        } else if (mode === "insert") {
          if (name === "audit_logs") {
            if (store.auditFailure) error = { message: "simulated_audit_failure" };
            else {
              store.directAuditInserts += 1;
              store.audit.push({ ...inserted, id: store.audit.length + 1 });
            }
          }
          data = inserted;
        }
        resolve({ data, error });
      },
    };
    return builder;
  };

  return {
    // The worker records audits through record_automation_audit(), so the stub
    // has to model that function's contract: one row per (action, event_id),
    // and recorded=false when the row already exists. The real atomicity is
    // proven against Postgres in check-audit-concurrency.py; this stand-in only
    // covers the worker's own logic.
    rpc: (name: string, args: Row) => {
      store.rpcCalls.push(name);
      // Mirrors claim_automation_inbox_events(): one statement that moves the
      // picked rows to processing, increments attempts and stamps processing_at,
      // so the worker's later update can be matched on that timestamp.
      if (name === "claim_automation_inbox_events") {
        const limit = Number(args.p_limit ?? 10);
        const picked = store.inbox
          .filter((row) => row.status === "received" && Number(row.attempts ?? 0) < 10
            && new Date(row.available_at ?? 0).getTime() <= Date.now())
          .sort((a, b) => (Number(a.priority ?? 5) - Number(b.priority ?? 5))
            || (new Date(a.available_at).getTime() - new Date(b.available_at).getTime())
            || (String(a.event_id) < String(b.event_id) ? -1 : 1))
          .slice(0, limit);
        const claimedRows = picked.map((row) => {
          row.status = "processing";
          row.attempts = Number(row.attempts ?? 0) + 1;
          row.processing_at = new Date().toISOString();
          return { ...row };
        });
        return Promise.resolve({ data: claimedRows, error: null });
      }
      if (name !== "record_automation_audit") {
        return Promise.resolve({ data: null, error: { message: `unexpected rpc ${name}` } });
      }
      if (store.auditFailure) {
        return Promise.resolve({ data: null, error: { message: "simulated_audit_failure" } });
      }
      const action = String(args.p_action);
      const eventId = String(args.p_event_id ?? "").trim();
      const details = { ...(args.p_details as Row ?? {}) };
      if (eventId !== "") {
        const existing = store.audit.find((row) =>
          row.action === action && String(row.details?.event_id ?? "") === eventId);
        if (existing) return Promise.resolve({ data: { recorded: false, audit_id: existing.id }, error: null });
        details.event_id = eventId;
      }
      const row = {
        action, result: "success", source: String(args.p_source ?? "automation-worker"),
        target_uid: args.p_target_uid ?? null, details, id: store.audit.length + 1,
      };
      store.audit.push(row);
      return Promise.resolve({ data: { recorded: true, audit_id: row.id }, error: null });
    },
    from: (name: string) => {
      if (name === "automation_endpoints") {
        const builder: any = {
          select() { return builder; },
          eq() { return builder; },
          maybeSingle: () => Promise.resolve({ data: store.endpoint, error: null }),
          update() { return builder; },
        };
        return builder;
      }
      return table(name);
    },
  };
}

// The relay. `reachable` decides whether its host answers the probe.
function makeFetch(store: Store, relay: { reachable: boolean; calls: number }) {
  return async (input: any, init?: any) => {
    const url = String(input);
    if (url.includes("/rest/v1/")) {
      throw new Error(`unexpected REST call: ${url}`);
    }
    relay.calls++;
    if (!relay.reachable) throw new TypeError("network unreachable");
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
  };
}

// ---------------------------------------------------------------------------
// Harness
// ---------------------------------------------------------------------------

let passed = 0;
const failures: string[] = [];
function check(name: string, condition: boolean, detail = "") {
  if (condition) passed++;
  else failures.push(detail ? `${name} — ${detail}` : name);
}

function reset(): Store {
  const store = new Store();
  store.endpoint = { endpoint_url: "https://n8n.example/webhook", shared_secret: "endpoint-secret", enabled: true };
  return store;
}

async function run(store: Store, opts: { relay?: { reachable: boolean; calls: number }; body?: Row; secret?: string }) {
  const relay = opts.relay ?? { reachable: true, calls: 0 };
  (globalThis as any).__createClient = () => makeClient(store);
  (globalThis as any).fetch = makeFetch(store, relay);
  const headers: Record<string, string> = { "content-type": "application/json" };
  if (opts.secret !== "") headers["x-alfaeq-worker-secret"] = opts.secret ?? "endpoint-secret";
  const response = await handler!(new Request("http://worker.test", {
    method: "POST", headers, body: JSON.stringify(opts.body ?? { limit: 5 }),
  }));
  return { status: response.status, body: await response.json(), relay };
}

function seedInbox(store: Store, eventId: string, eventType: string, data: Row) {
  store.inbox.push({
    id: `row-${store.inbox.length + 1}`, event_id: eventId, source: "supabase", version: 1,
    event_type: eventType, occurred_at: new Date().toISOString(), data,
    received_at: new Date().toISOString(), status: "received", attempts: 0,
    available_at: new Date(Date.now() - 1000).toISOString(), processing_at: null,
  });
}

const ORDER_DATA = {
  aggregateId: "order-abc", customerId: "user-123", paymentMethod: "wallet", status: "pending",
};
const LEDGER_DATA = {
  aggregateType: "wallet_ledger", aggregateId: "ledger-1",
  data: { source: "supabase", table: "wallet_ledger", operation: "INSERT",
    record: { id: "led-1", wallet_uid: "user-123", user_id: "user-123", entry_type: "credit", amount: 1500.5 } },
};

// ---------------------------------------------------------------------------
// The four n8n states
// ---------------------------------------------------------------------------

// 1. unconfigured: no row at all
{
  const store = reset();
  store.endpoint = null;
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  const { status, body, relay } = await run(store, { secret: "worker-secret" });
  check("unconfigured: request accepted via the worker secret", status === 200, `status ${status}`);
  check("unconfigured: the event was processed", body.processed === 1, JSON.stringify(body));
  check("unconfigured: endpoint state reported", body.endpointState === "unconfigured", body.endpointState);
  check("unconfigured: the relay was never contacted", relay.calls === 0, `calls ${relay.calls}`);
  check("unconfigured: an audit row was written", store.audit.length === 1, `audit ${store.audit.length}`);
  check("unconfigured: audit carries the order id",
    store.audit[0]?.details?.order_id === "order-abc", JSON.stringify(store.audit[0]?.details));
}

// 2. disabled
{
  const store = reset();
  store.endpoint = { endpoint_url: "https://n8n.example/webhook", shared_secret: "endpoint-secret", enabled: false };
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  const { status, body, relay } = await run(store, { secret: "worker-secret" });
  check("disabled: request accepted via the worker secret", status === 200, `status ${status}`);
  check("disabled: the event was processed", body.processed === 1, JSON.stringify(body));
  check("disabled: endpoint state reported", body.endpointState === "disabled", body.endpointState);
  check("disabled: the relay was never contacted", relay.calls === 0, `calls ${relay.calls}`);
  check("disabled: an audit row was written", store.audit.length === 1);
}

// 3. configured but the host is unreachable
{
  const store = reset();
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  const { status, body, relay } = await run(store, { secret: "endpoint-secret", relay: { reachable: false, calls: 0 } });
  check("unreachable: request accepted", status === 200, `status ${status}`);
  check("unreachable: the event was still processed", body.processed === 1, JSON.stringify(body));
  check("unreachable: relayReachable is false", body.relayReachable === false);
  check("unreachable: the relay was probed once", relay.calls === 1, `calls ${relay.calls}`);
  check("unreachable: an audit row was written", store.audit.length === 1);
}

// 4. configured and working
{
  const store = reset();
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  const { status, body, relay } = await run(store, { secret: "endpoint-secret", relay: { reachable: true, calls: 0 } });
  check("configured: request accepted", status === 200, `status ${status}`);
  check("configured: the event was processed", body.processed === 1, JSON.stringify(body));
  check("configured: relayReachable is true", body.relayReachable === true);
  check("configured: relay probed then delivered", relay.calls === 2, `calls ${relay.calls}`);
  check("configured: delivery recorded in the action result",
    store.inbox[0].action_result?.external === "delivered", JSON.stringify(store.inbox[0].action_result));
}

// ---------------------------------------------------------------------------
// Payloads through the real handler
// ---------------------------------------------------------------------------

{
  const store = reset();
  seedInbox(store, "wallet_ledger.created:ledger-1:1", "wallet_ledger.created", LEDGER_DATA);
  const { body } = await run(store, { secret: "endpoint-secret" });
  check("ledger: processed, not skipped", body.processed === 1, JSON.stringify(body));
  check("ledger: amount read from data.data.record", store.audit[0]?.details?.amount === 1500.5,
    JSON.stringify(store.audit[0]?.details));
  check("ledger: uid read from data.data.record", store.audit[0]?.target_uid === "user-123",
    store.audit[0]?.target_uid);
}

{
  const store = reset();
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  await run(store, { secret: "endpoint-secret" });
  check("order: action recorded", store.inbox[0].action === "order.track", store.inbox[0].action);
  check("order: result carries the order id", store.inbox[0].action_result?.orderId === "order-abc",
    JSON.stringify(store.inbox[0].action_result));
  check("order: the event id is not used as the order id",
    store.inbox[0].action_result?.orderId !== "order.created:order-abc:v1");
}

// ---------------------------------------------------------------------------
// Idempotency, claim races, retries
// ---------------------------------------------------------------------------

// Replaying the same event must not run the action twice.
{
  const store = reset();
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  await run(store, { secret: "endpoint-secret" });
  const auditAfterFirst = store.audit.length;
  const { body } = await run(store, { secret: "endpoint-secret" });
  check("idempotency: a processed event is not claimed again", body.claimed === 0, JSON.stringify(body));
  check("idempotency: no second audit row", store.audit.length === auditAfterFirst,
    `${auditAfterFirst} -> ${store.audit.length}`);
}

// The claim must be the database's atomic function. A select-then-update here
// would let two overlapping invocations take the same event, and a CASE-ordered
// select cannot use an index, so money events queue behind catalog sync.
{
  const store = reset();
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  await run(store, { secret: "endpoint-secret" });
  check("claim: the worker claims through claim_automation_inbox_events",
    store.rpcCalls.includes("claim_automation_inbox_events"), JSON.stringify(store.rpcCalls));
  const claimUpdate = store.updates.find((u) => u.table === "automation_event_inbox"
    && u.patch.status === "processing");
  check("claim: the worker no longer claims with its own update",
    claimUpdate === undefined, JSON.stringify(claimUpdate?.filter));
}

// Two concurrent workers: the second claim must find the row already processing.
{
  const store = reset();
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  (globalThis as any).__createClient = () => makeClient(store);
  (globalThis as any).fetch = makeFetch(store, { reachable: true, calls: 0 });
  const request = () => handler!(new Request("http://worker.test", {
    method: "POST",
    headers: { "content-type": "application/json", "x-alfaeq-worker-secret": "endpoint-secret" },
    body: JSON.stringify({ limit: 5 }),
  }));
  const [a, b] = await Promise.all([request(), request()]);
  const bodies = [await a.json(), await b.json()];
  const totalClaimed = bodies.reduce((sum, x) => sum + (x.claimed ?? 0), 0);
  check("race: only one worker claims the row", totalClaimed === 1, `claimed ${totalClaimed}`);
  check("race: only one audit row", store.audit.length === 1, `audit ${store.audit.length}`);
}

// The audit write must go through the atomic function. A plain insert here would
// reintroduce the SELECT-then-INSERT race that two overlapping workers hit.
{
  const store = reset();
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  await run(store, { secret: "endpoint-secret" });
  check("atomicity: the audit is written through record_automation_audit",
    store.rpcCalls.includes("record_automation_audit"), JSON.stringify(store.rpcCalls));
  check("atomicity: no direct insert into audit_logs", store.directAuditInserts === 0,
    `${store.directAuditInserts} direct insert(s)`);
}

// A failing action is retried with backoff, then parked at the attempt cap.
{
  const store = reset();
  store.auditFailure = true;
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  const { status, body } = await run(store, { secret: "endpoint-secret" });
  check("retry: a failing action reports failure", status === 502, `status ${status}`);
  check("retry: failed count is 1", body.failed === 1, JSON.stringify(body));
  check("retry: the row is returned to the queue", store.inbox[0].status === "received", store.inbox[0].status);
  check("retry: the attempt was counted", store.inbox[0].attempts === 1, String(store.inbox[0].attempts));
  check("retry: the error is recorded", String(store.inbox[0].last_error).includes("audit_insert_failed"),
    String(store.inbox[0].last_error));
  check("retry: backoff pushed available_at forward",
    new Date(store.inbox[0].available_at).getTime() > Date.now(), String(store.inbox[0].available_at));
}

{
  const store = reset();
  store.auditFailure = true;
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  store.inbox[0].attempts = 9;
  const { body } = await run(store, { secret: "endpoint-secret" });
  check("retry: the tenth attempt parks the row as failed", store.inbox[0].status === "failed",
    `${store.inbox[0].status} / ${JSON.stringify(body)}`);
}

// A row already at the attempt cap is never selected again.
{
  const store = reset();
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  store.inbox[0].attempts = 10;
  const { body } = await run(store, { secret: "endpoint-secret" });
  check("retry: exhausted rows are not candidates", body.candidates === 0, JSON.stringify(body));
}

// ---------------------------------------------------------------------------
// Authorization surface
// ---------------------------------------------------------------------------

{
  const store = reset();
  const { status, body } = await run(store, { secret: "" });
  check("auth: no secret is rejected", status === 401, `status ${status}`);
  check("auth: rejection names the state, not the action", body.error === "unauthorized");
}

{
  const store = reset();
  const { status } = await run(store, { secret: "wrong" });
  check("auth: a wrong secret is rejected", status === 401, `status ${status}`);
}

{
  const store = reset();
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  (globalThis as any).__createClient = () => makeClient(store);
  (globalThis as any).fetch = makeFetch(store, { reachable: true, calls: 0 });
  const response = await handler!(new Request("http://worker.test", {
    method: "POST", headers: { "content-type": "application/json", "x-alfaeq-automation-secret": "endpoint-secret" },
    body: JSON.stringify({ limit: 5 }),
  }));
  check("auth: the database trigger's header is still accepted", response.status === 200, `status ${response.status}`);
}

{
  const store = reset();
  (globalThis as any).__createClient = () => makeClient(store);
  (globalThis as any).fetch = makeFetch(store, { reachable: true, calls: 0 });
  const response = await handler!(new Request("http://worker.test", { method: "GET" }));
  check("auth: non-POST is refused", response.status === 405, `status ${response.status}`);
}

// ---------------------------------------------------------------------------
// Retry idempotency
//
// The claim stops two workers owning one row. It does not stop one worker
// running the same row twice: if the process dies after the audit write and
// before the status update, reap_stale_automation_inbox() hands the row back
// and the retry used to append a second audit row for the same event.
// ---------------------------------------------------------------------------

{
  const store = reset();
  seedInbox(store, "order.created:order-abc:v1", "order.created", ORDER_DATA);
  await run(store, { relay: { reachable: false, calls: 0 } });
  const first = store.audit.filter((row) => row.action === "automation.order.created").length;
  check("idempotency: the first run records one audit row", first === 1, `found ${first}`);

  // Simulate the crash: the row is back in 'received' and runs again.
  store.inbox[0].status = "received";
  store.inbox[0].attempts = 1;
  await run(store, { relay: { reachable: false, calls: 0 } });
  const second = store.audit.filter((row) => row.action === "automation.order.created").length;
  check("idempotency: a retried event does not append a second audit row", second === 1, `found ${second}`);
  check("idempotency: the retry is still reported as processed", store.inbox[0].status === "processed", store.inbox[0].status);
  check("idempotency: the retry says so instead of pretending to work",
    (store.inbox[0].action_result as Row)?.duplicate === true, JSON.stringify(store.inbox[0].action_result));
}

{
  const store = reset();
  seedInbox(store, "wallet_ledger.created:ledger-1:v1", "wallet_ledger.created", LEDGER_DATA);
  await run(store, { relay: { reachable: false, calls: 0 } });
  store.inbox[0].status = "received";
  store.inbox[0].attempts = 1;
  await run(store, { relay: { reachable: false, calls: 0 } });
  const rows = store.audit.filter((row) => row.action === "automation.wallet_ledger").length;
  check("idempotency: a retried ledger event does not append a second audit row", rows === 1, `found ${rows}`);
}

// ---------------------------------------------------------------------------

try { (await import("node:fs")).unlinkSync(probePath); } catch { /* ignore */ }

if (failures.length) {
  console.error(`\nFAILED ${failures.length} of ${passed + failures.length}`);
  for (const failure of failures) console.error(`  - ${failure}`);
  process.exit(1);
}
console.log(`PASS ${passed} assertions`);
