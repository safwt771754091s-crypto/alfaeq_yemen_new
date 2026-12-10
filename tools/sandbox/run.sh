#!/usr/bin/env bash
# Rebuilds a throwaway Postgres from this repo alone and exercises checkout.
# No hosted project, no credentials, no cost: everything runs in one container
# that is deleted on exit.
#
# Usage: tools/sandbox/run.sh [container-name]
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
NAME="${1:-alfaeq-sandbox-run}"
PSQL=(docker exec -i "$NAME" psql -U postgres -d postgres)

cleanup() { docker rm -f "$NAME" >/dev/null 2>&1; }
trap cleanup EXIT

echo "== starting $NAME =="
docker run -d --name "$NAME" \
  -e POSTGRES_PASSWORD=postgres -e POSTGRES_USER=postgres -e POSTGRES_DB=postgres \
  postgres:15 >/dev/null || exit 1

for _ in $(seq 1 40); do
  docker exec "$NAME" pg_isready -U postgres >/dev/null 2>&1 && break
  sleep 2
done
docker exec "$NAME" pg_isready -U postgres >/dev/null 2>&1 || { echo "postgres did not start"; exit 1; }

echo "== bootstrapping Supabase-shaped roles and auth schema =="
docker cp "$ROOT/tools/sandbox/bootstrap.sql" "$NAME:/tmp/bootstrap.sql" >/dev/null
"${PSQL[@]}" -q -v ON_ERROR_STOP=1 -f /tmp/bootstrap.sql >/dev/null || exit 1
# Supabase's auth.users carries this column; profile triggers read it.
"${PSQL[@]}" -q -c "alter table auth.users add column if not exists raw_app_meta_data jsonb not null default '{}'::jsonb;" >/dev/null

echo "== standing in for platform services (storage, vault, realtime) =="
docker cp "$ROOT/tools/sandbox/platform_stubs.sql" "$NAME:/tmp/platform.sql" >/dev/null
"${PSQL[@]}" -q -v ON_ERROR_STOP=1 -f /tmp/platform.sql >/dev/null || exit 1

echo "== applying the baseline =="
docker cp "$ROOT/supabase/migrations/20261204000000_baseline_core_schema_v1.sql" "$NAME:/tmp/base.sql" >/dev/null
"${PSQL[@]}" -q -f /tmp/base.sql >/dev/null 2>&1
echo "   tables: $("${PSQL[@]}" -tAc "select count(*) from information_schema.tables where table_schema='public'")"

echo "== replaying migrations =="
applied=0; failed=0; : > /tmp/sandbox_failures.txt
for f in $(ls "$ROOT"/supabase/migrations/*.sql | grep -v baseline); do
  docker cp "$f" "$NAME:/tmp/m.sql" >/dev/null 2>&1
  if "${PSQL[@]}" -q -v ON_ERROR_STOP=1 -f /tmp/m.sql >/tmp/sandbox_mig.log 2>&1; then
    applied=$((applied + 1))
  else
    failed=$((failed + 1))
    echo "$(basename "$f")|$(grep -m1 ERROR /tmp/sandbox_mig.log | sed 's/psql:[^ ]* //')" >> /tmp/sandbox_failures.txt
  fi
done
echo "   applied $applied, failed $failed"
if [ "$failed" -gt 0 ]; then
  echo "   failures (see /tmp/sandbox_failures.txt):"
  cut -d'|' -f1,2 /tmp/sandbox_failures.txt | sed 's/^/     /'
fi

status=0

echo "== happy path =="
docker cp "$ROOT/tools/sandbox/purchase_scenario.sql" "$NAME:/tmp/purchase.sql" >/dev/null
if docker exec "$NAME" psql -U postgres -d postgres -v ON_ERROR_STOP=1 -f /tmp/purchase.sql \
     >/tmp/sandbox_purchase.log 2>&1; then
  grep -A4 "resulting order" /tmp/sandbox_purchase.log | tail -3
  grep -A4 "stock after purchase" /tmp/sandbox_purchase.log | tail -2
else
  echo "   FAILED"; tail -5 /tmp/sandbox_purchase.log; status=1
fi

echo "== failure paths =="
docker cp "$ROOT/tools/sandbox/failure_paths.sql" "$NAME:/tmp/failures.sql" >/dev/null
if docker exec "$NAME" psql -U postgres -d postgres -f /tmp/failures.sql \
     >/tmp/sandbox_failpaths.log 2>&1; then
  grep -E "PASS|FAIL" /tmp/sandbox_failpaths.log | sed 's/^ *//'
  if grep -q "^ *FAIL" /tmp/sandbox_failpaths.log; then status=1; fi
else
  echo "   FAILED to run"; status=1
fi

echo "== oversell race =="
docker cp "$ROOT/tools/sandbox/oversell_setup.sql" "$NAME:/tmp/oversell.sql" >/dev/null
docker cp "$ROOT/tools/sandbox/oversell_attempt.sql" "$NAME:/tmp/attempt.sql" >/dev/null
docker exec "$NAME" psql -U postgres -d postgres -q -f /tmp/oversell.sql >/dev/null 2>&1
docker exec "$NAME" psql -U postgres -d postgres -v uid=11111111-1111-1111-1111-111111111111 \
  -f /tmp/attempt.sql >/tmp/sandbox_b1.log 2>&1 &
sleep 0.2
docker exec "$NAME" psql -U postgres -d postgres -v uid=33333333-3333-3333-3333-333333333333 \
  -f /tmp/attempt.sql >/tmp/sandbox_b2.log 2>&1 &
wait
ok_count=$(grep -l "ord_" /tmp/sandbox_b1.log /tmp/sandbox_b2.log 2>/dev/null | wc -l)
rej_count=$(grep -l "insufficient stock" /tmp/sandbox_b1.log /tmp/sandbox_b2.log 2>/dev/null | wc -l)
echo "   orders accepted: $ok_count, rejected for stock: $rej_count (expected 1 and 1)"
if [ "$ok_count" -ne 1 ] || [ "$rej_count" -ne 1 ]; then
  echo "   FAILED: oversell guard did not hold"; status=1
fi

echo
if [ "$status" -eq 0 ]; then echo "RESULT: checkout behaves correctly"; else echo "RESULT: problems found"; fi
exit "$status"
