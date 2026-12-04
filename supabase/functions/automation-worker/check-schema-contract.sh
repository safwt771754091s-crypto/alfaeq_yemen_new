#!/usr/bin/env bash
# Verifies the schema contract the worker depends on, against a real Postgres.
#
# worker.test.ts proves the worker's logic with an in-memory stand-in, which by
# construction accepts any column name. This script covers the other half: that
# every column the worker writes really exists in the schema the migrations build.
#
# Usage: ./check-schema-contract.sh <postgres-container> [psql-user]
set -uo pipefail
cd "$(dirname "$0")" || exit 1

CONTAINER="${1:-pgperm}"
PSQL_USER="${2:-postgres}"

column_count() {
  docker exec -i "$CONTAINER" psql -U "$PSQL_USER" -d postgres -tAq -c "$1" 2>/dev/null
}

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

if [ "$fail" -ne 0 ]; then
  echo
  echo "FAIL: the worker writes a column this schema does not have"
  exit 1
fi
echo
echo "PASS: every column the worker writes exists"
