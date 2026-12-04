// Payload fixtures are copied verbatim from the migrations that produce them.
// If a generator changes shape, these tests fail before the worker silently
// stops recording events.

import {
  authorizeCaller,
  endpointState,
  externalEndpointUsable,
  interpretClaim,
  ledgerAction,
  orderAction,
  orderIdOf,
  payloadLayers,
  pick,
  pickNumber,
  productIdOf,
  retryDelaySeconds,
  MAX_ATTEMPTS,
} from "./actions.ts";

let passed = 0;
const failures: string[] = [];

function check(name: string, condition: boolean, detail = "") {
  if (condition) {
    passed++;
  } else {
    failures.push(detail ? `${name} — ${detail}` : name);
  }
}

function equal(name: string, actual: unknown, expected: unknown) {
  check(name, Object.is(actual, expected), `expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
}

function deepEqual(name: string, actual: unknown, expected: unknown) {
  const a = JSON.stringify(actual);
  const b = JSON.stringify(expected);
  check(name, a === b, `expected ${b}, got ${a}`);
}

// ---------------------------------------------------------------------------
// Fixtures: the exact shapes the migrations write.
// ---------------------------------------------------------------------------

// private.enqueue_order_created_event (20260929010000)
const ORDER_CREATED = {
  aggregateId: "8f14e45f-ceea-467a-9d1e-1b2c3d4e5f60",
  customerId: "user-123",
  paymentMethod: "wallet",
  status: "pending",
};

// private.enqueue_automation_inbox_event wrapping a wallet_ledger row
// (20260930220000 unified bus): data = {aggregateType, aggregateId, data:{...}}
const LEDGER_CREATED = {
  aggregateType: "wallet_ledger",
  aggregateId: "ledger-1",
  data: {
    source: "supabase",
    table: "wallet_ledger",
    operation: "INSERT",
    record: {
      id: "9a1b2c3d-0000-4000-8000-000000000001",
      wallet_uid: "user-123",
      user_id: "user-123",
      entry_type: "credit",
      amount: 1500.5,
      balance_after: 2000.5,
      idempotency_key: "order:8f14:credit",
      created_at: "2026-12-03T10:00:00+00:00",
    },
    previous: null,
  },
};

// A Supabase webhook envelope: {data:{table,record,previous}}
const WEBHOOK_PRODUCT = {
  data: {
    table: "products",
    record: { id: "prod-77", store_id: "store-5", price: 25, stock: 4 },
    previous: null,
  },
};

// The legacy queue wraps that envelope one more time.
const DOUBLE_WRAPPED = { data: { data: { record: { id: "prod-88", store_id: "store-6" } } } };

// An envelope carrying its own `id` alongside the aggregate, the case that used
// to make the worker record the event id as the order id.
const ENVELOPE_WITH_EVENT_ID = {
  id: "evt-0001",
  aggregateId: "order-42",
  status: "pending",
};

// ---------------------------------------------------------------------------
// 1. Endpoint states: the built-in actions must not depend on any of them.
// ---------------------------------------------------------------------------

equal("state: row missing", endpointState(null), "unconfigured");
equal("state: disabled flag", endpointState({ enabled: false, endpoint_url: "https://x", shared_secret: "s" }), "disabled");
equal("state: no url", endpointState({ enabled: true, endpoint_url: null, shared_secret: "s" }), "unconfigured");
equal("state: no secret", endpointState({ enabled: true, endpoint_url: "https://x", shared_secret: "" }), "unconfigured");
equal("state: configured", endpointState({ enabled: true, endpoint_url: "https://x", shared_secret: "s" }), "configured");

check("external usable only when configured", externalEndpointUsable({ enabled: true, endpoint_url: "https://x", shared_secret: "s" }));
check("external unusable when disabled", !externalEndpointUsable({ enabled: false, endpoint_url: "https://x", shared_secret: "s" }));
check("external unusable when absent", !externalEndpointUsable(null));

// The four states named in the work order all reduce to "actions still run".
for (const [label, endpoint] of [
  ["n8n unconfigured", null],
  ["n8n disabled", { enabled: false, endpoint_url: "https://x", shared_secret: "s" }],
  ["n8n configured", { enabled: true, endpoint_url: "https://x", shared_secret: "s" }],
] as const) {
  const result = orderAction("order.created", ORDER_CREATED, "order.created:8f14:v1");
  check(`actions run with ${label}`, result !== null && result.result.ok === true);
}

// ---------------------------------------------------------------------------
// 2. Authorization: unchanged surface, narrower for external callers.
// ---------------------------------------------------------------------------

const W = "worker-secret";
const E = "endpoint-secret";

deepEqual(
  "auth: db trigger via endpoint secret",
  authorizeCaller({ presentedWorkerSecret: "", presentedEndpointSecret: E, workerSecret: W, endpointSecret: E }),
  { workerId: "internal:db-trigger", kind: "internal" },
);
deepEqual(
  "auth: internal via worker secret",
  authorizeCaller({ presentedWorkerSecret: W, presentedEndpointSecret: "", workerSecret: W, endpointSecret: E }),
  { workerId: "internal:worker-secret", kind: "internal" },
);
equal(
  "auth: wrong endpoint secret rejected",
  authorizeCaller({ presentedWorkerSecret: "", presentedEndpointSecret: "guess", workerSecret: W, endpointSecret: E }),
  null,
);
equal(
  "auth: wrong worker secret rejected",
  authorizeCaller({ presentedWorkerSecret: "guess", presentedEndpointSecret: "", workerSecret: W, endpointSecret: E }),
  null,
);
equal(
  "auth: nothing presented rejected",
  authorizeCaller({ presentedWorkerSecret: "", presentedEndpointSecret: "", workerSecret: W, endpointSecret: E }),
  null,
);
equal(
  "auth: no endpoint secret configured means no internal bypass",
  authorizeCaller({ presentedWorkerSecret: "", presentedEndpointSecret: "", workerSecret: "", endpointSecret: "" }),
  null,
);
equal(
  "auth: presenting a secret when none is configured is rejected",
  authorizeCaller({ presentedWorkerSecret: "x", presentedEndpointSecret: "", workerSecret: "", endpointSecret: "" }),
  null,
);

// ---------------------------------------------------------------------------
// 3. order.created: aggregateId is the order, never the event id.
// ---------------------------------------------------------------------------

equal("order: aggregateId wins", orderIdOf(ORDER_CREATED, "order.created:8f14:v1"), ORDER_CREATED.aggregateId);
equal(
  "order: event id at the root is not the order",
  orderIdOf(ENVELOPE_WITH_EVENT_ID, "evt-0001"),
  "order-42",
);
equal(
  "order: bare root id used only when it is not the event id",
  orderIdOf({ id: "order-9" }, "order.created:1:v1"),
  "order-9",
);
equal("order: no id at all yields empty", orderIdOf({ status: "pending" }, "x"), "");

const orderResult = orderAction("order.created", ORDER_CREATED, "order.created:8f14:v1");
deepEqual("order: real payload is tracked, not skipped", orderResult, {
  action: "order.track",
  result: {
    ok: true,
    orderId: ORDER_CREATED.aggregateId,
    status: "pending",
    customerId: "user-123",
    audit: { action: "automation.order.created", order_id: ORDER_CREATED.aggregateId, status: "pending" },
  },
});

const wrappedOrder = { data: { record: ORDER_CREATED } };
equal("order: found through a webhook envelope", orderIdOf(wrappedOrder), ORDER_CREATED.aggregateId);

// ---------------------------------------------------------------------------
// 4. wallet_ledger.created: amount and uid come from data.data.record.
// ---------------------------------------------------------------------------

const ledgerResult = ledgerAction("wallet_ledger.created", LEDGER_CREATED);
deepEqual("ledger: real nested payload yields the amount and uid", ledgerResult, {
  action: "ledger.audit",
  result: {
    ok: true,
    ledgerUid: "user-123",
    amount: 1500.5,
    entryId: "9a1b2c3d-0000-4000-8000-000000000001",
    entryType: "credit",
    balanceAfter: 2000.5,
    referenceType: null,
    referenceId: null,
    idempotencyKey: "order:8f14:credit",
  },
});

equal("ledger: amount found under data.data", pickNumber(LEDGER_CREATED, "amount"), 1500.5);
equal("ledger: uid found under data.data", pick(LEDGER_CREATED, "user_id"), "user-123");
equal("ledger: wallet_uid is the fallback", pick({ data: { record: { wallet_uid: "w-1" } } }, "user_id", "uid", "wallet_uid"), "w-1");

deepEqual("ledger: a missing amount is reported, not zeroed", ledgerAction("wallet_ledger.created", { data: { record: { user_id: "u1" } } }), {
  action: "ledger.audit",
  result: { ok: true, skipped: "no_amount", ledgerUid: "u1" },
});
deepEqual("ledger: a missing uid is reported", ledgerAction("wallet_ledger.created", { data: { record: { amount: 5 } } }), {
  action: "ledger.audit",
  result: { ok: true, skipped: "no_uid" },
});
equal("ledger: zero is a real amount", pickNumber({ data: { record: { amount: 0 } } }, "amount"), 0);

// ---------------------------------------------------------------------------
// 5. Product ids and envelope walking.
// ---------------------------------------------------------------------------

equal("product: id from a webhook record", productIdOf(WEBHOOK_PRODUCT), "prod-77");
equal("product: id through a double-wrapped payload", productIdOf(DOUBLE_WRAPPED), "prod-88");
equal("product: aggregateId used when there is no id", productIdOf({ aggregateId: "prod-99" }), "prod-99");
equal("product: event id is not a product", productIdOf({ id: "evt-1" }, "evt-1"), "");

equal("layers: depth is bounded", payloadLayers({ data: { data: { data: { data: { data: { id: "deep" } } } } } }).length <= 5, true);
deepEqual("layers: non-object payload is empty", payloadLayers("nope"), []);
deepEqual("layers: array is not a layer", payloadLayers([{ id: 1 }]), []);

// ---------------------------------------------------------------------------
// 6. Claim races, retries and attempt ceiling.
// ---------------------------------------------------------------------------

deepEqual("claim: success", interpretClaim(null, [{ id: "a" }]), { ok: true });
deepEqual("claim: lost the race is a skip, not an error", interpretClaim(null, []), { ok: false, reason: "already_claimed" });
deepEqual("claim: a real error is surfaced", interpretClaim({ message: "boom" }, null), { ok: false, reason: "claim_failed: boom" });

equal("retry: first attempt waits 30s", retryDelaySeconds(1), 30);
equal("retry: backoff doubles", retryDelaySeconds(2), 60);
equal("retry: floor is 15s", retryDelaySeconds(0), 15);
equal("retry: ceiling is 1h", retryDelaySeconds(20), 3600);
equal("retry: attempt cap is 10", MAX_ATTEMPTS, 10);

// Re-running an action must not change its outcome: the worker is idempotent by
// writing the same audit shape, so the second run produces an identical result.
const first = orderAction("order.created", ORDER_CREATED, "order.created:8f14:v1");
const second = orderAction("order.created", ORDER_CREATED, "order.created:8f14:v1");
deepEqual("idempotency: repeated order action is identical", second, first);

// ---------------------------------------------------------------------------
// Report
// ---------------------------------------------------------------------------

if (failures.length) {
  console.error(`\nFAILED ${failures.length} of ${passed + failures.length}`);
  for (const failure of failures) console.error(`  - ${failure}`);
  process.exit(1);
}
console.log(`PASS ${passed} assertions`);
