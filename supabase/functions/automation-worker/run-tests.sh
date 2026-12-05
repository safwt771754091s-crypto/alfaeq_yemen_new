#!/usr/bin/env bash
# Runs the automation-worker test suites. Node's type stripping is enough: the
# worker has no runtime dependency on Deno in these tests because index.ts is
# loaded through a stub that only supplies Deno.env and Deno.serve.
set -uo pipefail
cd "$(dirname "$0")" || exit 1

failed=0
for suite in actions.test.ts auth-parity.test.ts worker.test.ts; do
  printf '%-22s ' "$suite"
  if node --experimental-strip-types "$suite" 2>&1 | tail -1; then
    :
  else
    failed=1
  fi
done

# Optional: prove the columns the worker writes exist in a real schema.
if [ "${1:-}" != "" ]; then
  echo
  ./check-schema-contract.sh "$@"
  [ $? -ne 0 ] && failed=1
fi
exit $failed
