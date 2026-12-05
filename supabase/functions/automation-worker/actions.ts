// Pure decision logic for the automation worker: no Deno, no Supabase, no
// network. index.ts owns the I/O; this module owns what the worker decides.
// Keeping it separate is what makes the four n8n states and the real payload
// shapes testable without a database.

export type Endpoint = {
  endpoint_url?: string | null;
  shared_secret?: string | null;
  enabled?: boolean | null;
} | null;

export type EndpointState = "configured" | "unconfigured" | "disabled";

/** Which of the three configuration states the automation_endpoints row is in. */
export function endpointState(endpoint: Endpoint): EndpointState {
  if (!endpoint) return "unconfigured";
  if (endpoint.enabled === false) return "disabled";
  if (!endpoint.endpoint_url || !endpoint.shared_secret) return "unconfigured";
  return "configured";
}

/**
 * A configured endpoint is the only case where the external relay can be used.
 * Nothing about the built-in actions depends on this value.
 */
export function externalEndpointUsable(endpoint: Endpoint): boolean {
  return endpointState(endpoint) === "configured";
}

export type Caller = { workerId: string; kind: "internal" | "external" };

/**
 * Who is allowed to invoke the worker.
 *
 * Both secrets are credentials, not configuration flags: the database trigger
 * reads the endpoint secret from automation_endpoints and cannot fire without
 * it, and accepting unauthenticated calls to a function that runs
 * SECURITY DEFINER work with the service-role key would be strictly worse than
 * requiring one. So the caller must present one of them, exactly as before.
 *
 * `x-alfaeq-worker-secret` carries either secret, because that is the header the
 * database trigger, the stale-claim recovery function and developer-control all
 * send. Matching it against the worker secret as well is additive; no caller
 * that authenticated before loses access, and none gains it.
 */
export function authorizeCaller(input: {
  presentedWorkerSecret: string;
  presentedEndpointSecret: string;
  workerSecret: string;
  endpointSecret: string;
}): Caller | null {
  const { presentedWorkerSecret, presentedEndpointSecret, workerSecret, endpointSecret } = input;
  const presented = [presentedWorkerSecret, presentedEndpointSecret].filter((value) => value !== "");
  if (presented.length === 0) return null;
  if (workerSecret && presented.includes(workerSecret)) {
    return { workerId: "internal:worker-secret", kind: "internal" };
  }
  if (endpointSecret && presented.includes(endpointSecret)) {
    return { workerId: "internal:db-trigger", kind: "internal" };
  }
  return null;
}

type Record_ = Record<string, unknown>;

function isRecord(value: unknown): value is Record_ {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Breadth-first walk of the nesting the producers actually use:
 *
 *   order.created      {aggregateId, customerId, paymentMethod, status}
 *   *.created/updated  {aggregateType, aggregateId, data:{source,table,record}}
 *   gateway/webhook    {data:{table,record,previous}} and {data:{data:{record}}}
 *
 * The order matters: an outer object is visited before the record it wraps, so a
 * caller-supplied `id` on the envelope can never shadow the row's own id.
 */
export function payloadLayers(data: unknown): Record_[] {
  const layers: Record_[] = [];
  const queue: Array<{ node: unknown; depth: number }> = [{ node: data, depth: 0 }];
  while (queue.length) {
    const { node, depth } = queue.shift()!;
    if (!isRecord(node) || depth > 4) continue;
    layers.push(node);
    for (const key of ["data", "record", "previous"]) {
      if (key in node) queue.push({ node: node[key], depth: depth + 1 });
    }
  }
  return layers;
}

/** First non-empty string for any of `keys`, searching the layers in order. */
export function pick(data: unknown, ...keys: string[]): string {
  for (const layer of payloadLayers(data)) {
    for (const key of keys) {
      const value = layer[key];
      if (value === undefined || value === null) continue;
      const text = String(value);
      if (text !== "") return text;
    }
  }
  return "";
}

/** First finite number for any of `keys`. Zero is a valid amount, so it is kept. */
export function pickNumber(data: unknown, ...keys: string[]): number | null {
  for (const layer of payloadLayers(data)) {
    for (const key of keys) {
      const value = layer[key];
      if (value === undefined || value === null || value === "") continue;
      const number = Number(value);
      if (Number.isFinite(number)) return number;
    }
  }
  return null;
}

/**
 * The order id. `aggregateId` comes first because `order.created` carries the
 * order only under that name; `id` is the last resort and is skipped when it is
 * the event's own id, which would otherwise be recorded as the order.
 */
export function orderIdOf(data: unknown, eventId = ""): string {
  const aggregateId = pick(data, "aggregateId", "aggregate_id");
  if (aggregateId) return aggregateId;
  const named = pick(data, "order_id", "orderId");
  if (named) return named;
  const bare = pick(data, "id");
  if (bare && bare !== eventId) return bare;
  return "";
}

/** The product id. A product row's primary key is `id`; there is no product_id column. */
export function productIdOf(data: unknown, eventId = ""): string {
  const named = pick(data, "product_id", "productId");
  if (named) return named;
  const aggregateId = pick(data, "aggregateId", "aggregate_id");
  if (aggregateId) return aggregateId;
  const bare = pick(data, "id");
  if (bare && bare !== eventId) return bare;
  return "";
}

export type OrderAction = { action: string; result: Record_ };
export type LedgerAction = { action: string; result: Record_ };

/** order.created / order.updated: record the transition for operators. */
export function orderAction(eventType: string, data: unknown, eventId = ""): OrderAction | null {
  if (eventType !== "order.created" && eventType !== "order.updated") return null;
  const orderId = orderIdOf(data, eventId);
  if (!orderId) return { action: "order.track", result: { ok: true, skipped: "no_order_id" } };
  const status = pick(data, "status") || null;
  const customerId = pick(data, "customerId", "customer_id") || null;
  return {
    action: "order.track",
    result: { ok: true, orderId, status, customerId, audit: { action: `automation.${eventType}`, order_id: orderId, status } },
  };
}

/**
 * wallet_ledger.created: the unified bus nests the row under
 * `data.data.record`, while the direct generators put it at the top. Both work
 * because the lookup walks layers, but the amount must never be guessed: a
 * missing amount is reported, not defaulted to 0.
 *
 * The fields read here are the columns `public.wallet_ledger` actually has
 * (`wallet_uid`, `user_id`, `entry_type`, `amount`, `balance_after`,
 * `reference_type`, `reference_id`, `idempotency_key`). There is no `currency`
 * column, so none is reported.
 */
export function ledgerAction(eventType: string, data: unknown): LedgerAction | null {
  if (eventType !== "wallet_ledger.created" && eventType !== "wallet.ledger_created") return null;
  const ledgerUid = pick(data, "wallet_uid", "user_id", "uid");
  if (!ledgerUid) return { action: "ledger.audit", result: { ok: true, skipped: "no_uid" } };
  const amount = pickNumber(data, "amount");
  if (amount === null) return { action: "ledger.audit", result: { ok: true, skipped: "no_amount", ledgerUid } };
  return {
    action: "ledger.audit",
    result: {
      ok: true,
      ledgerUid,
      amount,
      entryId: pick(data, "id", "entry_id") || null,
      entryType: pick(data, "entry_type") || null,
      balanceAfter: pickNumber(data, "balance_after"),
      referenceType: pick(data, "reference_type") || null,
      referenceId: pick(data, "reference_id") || null,
      idempotencyKey: pick(data, "idempotency_key") || null,
    },
  };
}

/** Deterministic view of a claim failure, so retries and skips are explainable. */
export type ClaimOutcome = { ok: true } | { ok: false; reason: string };

export function interpretClaim(error: { message?: string } | null, claimedRows: unknown[] | null): ClaimOutcome {
  if (error) return { ok: false, reason: `claim_failed: ${error.message ?? "unknown"}` };
  if (!claimedRows || claimedRows.length === 0) return { ok: false, reason: "already_claimed" };
  return { ok: true };
}

/** Exponential backoff with a 15s floor and a 1h ceiling. */
export function retryDelaySeconds(attempt: number): number {
  return Math.min(3600, Math.max(15, Math.pow(2, attempt) * 15));
}

/** After this many attempts an event is parked as failed instead of retried. */
export const MAX_ATTEMPTS = 10;
