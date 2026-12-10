#!/usr/bin/env bash
# Rebuilds the schema from supabase/migrations alone and checks out a cart.
# Runs against an already-running Postgres (CI service container or any local
# instance) described by the standard PG* variables. Creates no resources.
#
# Fails when:
#   * the rebuild gets worse than the recorded budget below, or
#   * checkout stops behaving correctly.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
REPORT="$ROOT/rebuild-report.txt"
FAILURES="$ROOT/migration-failures.txt"

# Known gaps, not regressions: migrations that call production-only functions
# (create_support_thread, adjust_product_inventory, rls_auto_enable,
# private.assign_order_driver, private.ensure_driver_profile) or need the
# pgroonga extension, which stock Postgres does not ship. Lower this as those
# get captured; never raise it to make a build pass.
KNOWN_FAILURE_BUDGET=9

psql_q() { psql -v ON_ERROR_STOP=1 -q "$@"; }

COUNTS=/tmp/rebuild_counts.txt
WALLET_ACL_FAILURE=/tmp/wallet_acl_failed
rm -f "$WALLET_ACL_FAILURE"
: > "$COUNTS"

{
  echo "== rebuilding from the repo alone =="
  # A second run over an existing database reports already-created objects as
  # failures, which reads as a regression. The sandbox applies files directly,
  # so the presence of a core table is the reliable "not empty" signal.
  if [ "$(psql -tAc "select to_regclass('public.orders') is not null" 2>/dev/null)" = "t" ]; then
    echo "::error::this database already contains the schema; point the script at an empty database"
    exit 1
  fi
  psql_q -f "$ROOT/tools/sandbox/bootstrap.sql" >/dev/null || exit 1
  psql_q -c "alter table auth.users add column if not exists raw_app_meta_data jsonb not null default '{}'::jsonb;" >/dev/null
  psql_q -f "$ROOT/tools/sandbox/platform_stubs.sql" >/dev/null 2>&1 || exit 1

  applied=0; failed=0
  : > "$FAILURES"
  # Baseline first: its tables predate the ledger but its filename version is recent.
  for f in $(ls "$ROOT"/supabase/migrations/*.sql | grep baseline) \
           $(ls "$ROOT"/supabase/migrations/*.sql | grep -v baseline); do
    if psql_q -f "$f" >/tmp/mig.log 2>&1; then
      applied=$((applied + 1))
    else
      failed=$((failed + 1))
      echo "$(basename "$f")|$(grep -m1 ERROR /tmp/mig.log | sed 's/psql:[^ ]* //')" >> "$FAILURES"
    fi
  done

  # This is a newly introduced production migration, not one of the known
  # historical gaps. It must apply cleanly on a repo-only rebuild.
  if grep -q '^20261209010000_restore_authenticated_private_invoker_targets_v1.sql|' "$FAILURES"; then
    echo "::error::the authenticated private-target grants migration failed in the sandbox"
    touch "$WALLET_ACL_FAILURE"
  fi

  echo "== wallet debit migration ACL regression =="
  # Re-open the exact dangerous privilege in this disposable Postgres only,
  # then execute the real migration file (not a hand-written simulation).
  # This proves the migration itself closes inherited PUBLIC access while
  # preserving the server-only public and private execution paths.
  if psql_q -c "grant execute on function public.wallet_debit(numeric,text,text,text,text) to public" >/dev/null 2>&1 \
     && psql_q -f "$ROOT/supabase/migrations/20261209020000_close_public_wallet_debit_v1.sql" >/tmp/wallet-migration.log 2>&1; then
    wallet_acl=$(psql -tA -c "select has_function_privilege('anon','public.wallet_debit(numeric,text,text,text,text)','execute')::text || '|' || has_function_privilege('authenticated','public.wallet_debit(numeric,text,text,text,text)','execute')::text || '|' || has_function_privilege('service_role','public.wallet_debit(numeric,text,text,text,text)','execute')::text || '|' || has_function_privilege('authenticated','private.wallet_debit_internal(numeric,text,text,text,text)','execute')::text || '|' || has_function_privilege('service_role','private.wallet_debit_internal(numeric,text,text,text,text)','execute')::text")
    echo "wallet ACL anon|authenticated|service_public|authenticated_internal|service_internal = $wallet_acl" | tee -a "$REPORT"
    if [ "$wallet_acl" != "false|false|true|false|true" ]; then
      echo "::error::wallet debit migration ACL mismatch: $wallet_acl"
      touch "$WALLET_ACL_FAILURE"
    fi
  else
    echo "::error::wallet debit migration failed in sandbox"
    tail -20 /tmp/wallet-migration.log
    touch "$WALLET_ACL_FAILURE"
  fi

  tables=$(psql -tAc "select count(*) from information_schema.tables where table_schema='public'")
  echo "applied=$applied failed=$failed tables=$tables"
  echo "$applied $failed" > "$COUNTS"
} | tee "$REPORT"

read -r applied failed < "$COUNTS" 2>/dev/null || true
if [ -z "${failed:-}" ]; then
  echo "::error::the rebuild did not report a result; see $REPORT"
  exit 1
fi
status=0
if [ -f "$WALLET_ACL_FAILURE" ]; then
  status=1
fi

if [ "${failed:-999}" -gt "$KNOWN_FAILURE_BUDGET" ]; then
  echo "::error::rebuild regressed: $failed failing migrations, budget is $KNOWN_FAILURE_BUDGET"
  cut -d'|' -f1,2 "$FAILURES"
  status=1
else
  echo "rebuild within budget ($failed <= $KNOWN_FAILURE_BUDGET)"
fi

echo "== checkout =="
if psql -v ON_ERROR_STOP=1 -f "$ROOT/tools/sandbox/purchase_scenario.sql" >/tmp/purchase.log 2>&1; then
  grep -A4 "resulting order" /tmp/purchase.log | tail -3 | tee -a "$REPORT"
  grep -A4 "stock after purchase" /tmp/purchase.log | tail -2 | tee -a "$REPORT"
else
  echo "::error::purchase scenario failed"
  tail -20 /tmp/purchase.log
  status=1
fi

echo "== failure paths =="
if psql -f "$ROOT/tools/sandbox/failure_paths.sql" >/tmp/failpaths.log 2>&1; then
  grep -E "PASS|FAIL" /tmp/failpaths.log | tee -a "$REPORT"
  grep -q "^ *FAIL" /tmp/failpaths.log && status=1
else
  echo "::error::failure paths did not run"
  tail -20 /tmp/failpaths.log
  status=1
fi

echo "== client access =="
# The purchase scenario runs as the owner, so it proves the logic, not the
# grants. This measures what an authenticated client can really call.
blocked=$(psql -tA -f "$ROOT/tools/sandbox/client_access_probe.sql" 2>/dev/null | tr -d '[:space:]')
echo "client-callable RPCs blocked by private grants: ${blocked:-unknown}" | tee -a "$REPORT"
if [ -n "${blocked:-}" ] && [ "$blocked" -gt 0 ]; then
  echo "::warning::$blocked client RPCs cannot run: their private target is not granted to authenticated"
fi

echo "== client role checkout =="
# Same paths as a real client: SET ROLE authenticated, so a missing grant fails
# here instead of in production.
if psql -f "$ROOT/tools/sandbox/client_role_check.sql" >/tmp/clientrole.log 2>&1; then
  if grep -qE "ord_[a-f0-9]{16}" /tmp/clientrole.log && grep -q "pending" /tmp/clientrole.log; then
    echo "authenticated can create an order, open a wallet and file a deposit" | tee -a "$REPORT"
  else
    echo "::error::client role checkout returned no order or no pending deposit"
    tail -20 /tmp/clientrole.log
    status=1
  fi
else
  echo "::error::client role checkout failed"
  grep -E "ERROR" /tmp/clientrole.log | head -5
  status=1
fi

echo "== oversell race =="
psql -q -f "$ROOT/tools/sandbox/oversell_setup.sql" >/dev/null 2>&1
psql -v uid=11111111-1111-1111-1111-111111111111 -f "$ROOT/tools/sandbox/oversell_attempt.sql" >/tmp/b1.log 2>&1 &
sleep 0.2
psql -v uid=33333333-3333-3333-3333-333333333333 -f "$ROOT/tools/sandbox/oversell_attempt.sql" >/tmp/b2.log 2>&1 &
wait
ok_count=$(grep -l "ord_" /tmp/b1.log /tmp/b2.log 2>/dev/null | wc -l)
rej_count=$(grep -l "insufficient stock" /tmp/b1.log /tmp/b2.log 2>/dev/null | wc -l)
echo "orders accepted: $ok_count, rejected for stock: $rej_count (expected 1 and 1)" | tee -a "$REPORT"
if [ "$ok_count" -ne 1 ] || [ "$rej_count" -ne 1 ]; then
  echo "::error::oversell guard did not hold"
  status=1
fi

exit "$status"
