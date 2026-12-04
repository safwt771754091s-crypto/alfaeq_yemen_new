#!/usr/bin/env bash
# Verifies the schema contract the worker depends on, against a real Postgres.
#
# worker.test.ts proves the worker's logic with an in-memory stand-in, which by
# construction accepts any column name. This script covers the other half: that
# every column the worker writes really exists in the schema the migrations build.
#
# Usage: ./check-schema-contract.sh <postgres-container> [psql-user] [database]
#        PGHOST=localhost PGPASSWORD=... ./check-schema-contract.sh   (a service)
set -uo pipefail
cd "$(dirname "$0")" || exit 1

TARGET="${1:-pgperm}"
PSQL_USER="${2:-postgres}"
DATABASE="${3:-postgres}"

# In CI the database is a service, not a container, so connect to it directly.
if [ -n "${PGHOST:-}" ]; then
  q() { psql -h "$PGHOST" -U "$PSQL_USER" -d "$DATABASE" -tAq -c "$1" 2>/dev/null; }
else
  q() { docker exec -i "$TARGET" psql -U "$PSQL_USER" -d "$DATABASE" -tAq -c "$1" 2>/dev/null; }
fi

column_count() { q "$1"; }

fail=0
check() {
  local label="$1" table="$2" expected="$3" columns="$4"
  local actual
  actual=$(column_count "select count(*) from information_schema.columns
    where table_schema='public' and table_name='$table'
      and column_name in ($columns)")
  if [ "$actual" = "$expected" ]; then
    printf '  ok    %-26s %s/%s columns\n' "$label" "$actual" "$expected"
  else
    printf '  FAIL  %-26s %s/%s columns present\n' "$label" "${actual:-0}" "$expected"
    fail=1
  fi
}

# Columns written by the worker, grouped by the statement that writes them.
check "audit_logs insert" audit_logs 5 "'action','result','source','target_uid','details'"
check "inbox claim + result" automation_event_inbox 8 "'status','attempts','last_error','processing_at','processed_at','available_at','action','action_result'"
check "legacy queue result" automation_events 6 "'status','attempts','last_error','available_at','action','action_result'"

# The worker records audits through this function instead of an insert, so a
# missing function breaks every event the same way a missing column would.
# oidvectortypes() is used instead of pg_get_function_identity_arguments(),
# which also prints parameter names once an argument has a default.
signature=$(q "select count(*) from pg_proc p join pg_namespace n on n.oid=p.pronamespace
  where n.nspname='public' and p.proname='record_automation_audit'
    and oidvectortypes(p.proargtypes)='text, text, jsonb, text, text'")
if [ "$signature" = "1" ]; then
  printf '  ok    %-26s %s\n' "record_automation_audit" "present"
else
  printf '  FAIL  %-26s %s\n' "record_automation_audit" "missing from public"
  fail=1
fi

if [ "$fail" -ne 0 ]; then
  echo
  echo "FAIL: the worker depends on a column or function this schema does not have"
  exit 1
fi
echo
echo "PASS: every column the worker writes exists"
