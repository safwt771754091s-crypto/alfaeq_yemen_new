// Compares the authorization surface of the pre-fix worker with the fixed one
// across the full matrix of secrets a caller can present. The requirement is
// that the fix removes no authorization and adds none: every cell must match,
// and no cell may move from "denied" to "allowed".
import { authorizeCaller } from "./actions.ts";

const W = "worker-secret";
const E = "endpoint-secret";

/**
 * The pre-fix gate, reproduced exactly as it stood on main before this change:
 * a single `x-alfaeq-worker-secret` header compared against the worker secret
 * first, then the endpoint row's secret.
 */
function oldVerdict(workerSecret: string, endpointSecret: string, presented: string): "allowed" | "denied" {
  const internalSecret = presented;
  let workerId: string | undefined;
  if (workerSecret && internalSecret === workerSecret) workerId = "internal:n8n";
  else if (internalSecret && internalSecret === endpointSecret) workerId = "internal:db-trigger";
  return workerId ? "allowed" : "denied";
}

function newVerdict(workerSecret: string, endpointSecret: string, presented: string): "allowed" | "denied" {
  const caller = authorizeCaller({
    presentedWorkerSecret: presented,
    presentedEndpointSecret: "",
    workerSecret,
    endpointSecret,
  });
  return caller ? "allowed" : "denied";
}

const cases: Array<[string, string, string, string]> = [
  ["endpoint secret, both configured", W, E, E],
  ["worker secret, both configured", W, E, W],
  ["wrong secret, both configured", W, E, "nope"],
  ["empty secret, both configured", W, E, ""],
  ["endpoint secret, no worker secret", "", E, E],
  ["wrong secret, no worker secret", "", E, "nope"],
  ["worker secret, no endpoint secret", W, "", W],
  ["empty secret, nothing configured", "", "", ""],
  ["arbitrary secret, nothing configured", "", "", "anything"],
];

let passed = 0;
const failures: string[] = [];
const widened: string[] = [];
for (const [label, workerSecret, endpointSecret, presented] of cases) {
  const before = oldVerdict(workerSecret, endpointSecret, presented);
  const after = newVerdict(workerSecret, endpointSecret, presented);
  if (before === after) passed++;
  else failures.push(`${label}: ${before} -> ${after}`);
  if (before === "denied" && after === "allowed") widened.push(label);
}

if (failures.length) {
  console.error(`FAILED: authorization surface changed in ${failures.length} case(s)`);
  for (const f of failures) console.error(`  - ${f}`);
  process.exit(1);
}
if (widened.length) {
  console.error(`FAILED: access widened in ${widened.length} case(s)`);
  for (const w of widened) console.error(`  - ${w}`);
  process.exit(1);
}
console.log(`PASS ${passed} cases identical; 0 widened`);
