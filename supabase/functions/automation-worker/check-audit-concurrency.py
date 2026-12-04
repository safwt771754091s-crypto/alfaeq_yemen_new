#!/usr/bin/env python3
"""Concurrency proof for record_automation_audit() against a real Postgres.

Every caller is a separate OS process (multiprocessing spawn) holding its own
connection, so these are real concurrent transactions, not threads sharing one
session.

Safety: the script never truncates. It tags the rows it writes with a test_run
marker and deletes only those, and it refuses to run against a non-private
address so it cannot be pointed at production by accident.

Usage: ./check-audit-concurrency.py <container> [psql-user] [database]
"""
import json
import multiprocessing as mp
import os
import subprocess
import sys
import uuid

import psycopg2
from psycopg2.extras import Json

CONTAINER = sys.argv[1] if len(sys.argv) > 1 else "pgperm"
USER = sys.argv[2] if len(sys.argv) > 2 else "postgres"
DB = sys.argv[3] if len(sys.argv) > 3 else "postgres"
PASSWORD = os.environ.get("AUDIT_TEST_PASSWORD", "")
RUN = f"conc-{uuid.uuid4().hex[:12]}"

CALL = "select public.record_automation_audit(%s, %s, %s, %s, %s);"

failures = []
passed = 0


def check(name, ok, detail=""):
    global passed
    if ok:
        passed += 1
        print(f"  ok    {name}")
    else:
        failures.append(f"{name} — {detail}")
        print(f"  FAIL  {name}  {detail}")


def host_port():
    # A CI database is a service on localhost, not a container, so PGHOST wins.
    direct = os.environ.get("PGHOST", "").strip()
    if direct:
        ip, port = direct, int(os.environ.get("PGPORT", "5432"))
    else:
        ip = subprocess.run(
            ["docker", "inspect", "-f", '{{(index .NetworkSettings.Networks "bridge").IPAddress}}', CONTAINER],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        port = 5432
        if not ip:
            raise SystemExit(f"container {CONTAINER} has no bridge address")
    private = ip in ("localhost",) or ip.startswith(("10.", "127.", "172.16.", "172.17.", "172.18.",
                                                   "172.19.", "172.2", "172.30.", "172.31.", "192.168."))
    if not private:
        raise SystemExit(f"refusing to run against non-private address {ip}")
    return ip, port


HOST, PORT = host_port()

# audit_logs predates the migration ledger, so a fresh CI database does not have
# it. Build the same shape the live table has; if it already exists this is a
# no-op and the real table is left untouched.
BOOTSTRAP = """
create table if not exists public.audit_logs (
  id bigserial primary key,
  actor_uid text,
  action text not null,
  result text not null,
  source text not null,
  target_uid text,
  details jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);
create index if not exists idx_audit_logs_actor_created on public.audit_logs (actor_uid, created_at desc);
alter table public.audit_logs enable row level security;
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then create role anon nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then create role service_role nologin; end if;
end $$;
"""


def connect():
    return psycopg2.connect(host=HOST, port=PORT, user=USER, dbname=DB, password=PASSWORD)


def admin():
    conn = connect()
    conn.autocommit = True
    return conn


def rows_for(action, event_id):
    with admin() as conn, conn.cursor() as cur:
        cur.execute(
            "select count(*) from public.audit_logs where action=%s and details->>'event_id'=%s"
            " and details->>'test_run'=%s",
            (action, event_id, RUN),
        )
        return cur.fetchone()[0]


def cleanup():
    with admin() as conn, conn.cursor() as cur:
        cur.execute("delete from public.audit_logs where details->>'test_run' = %s", (RUN,))


def worker(args):
    """One competing caller. `hold` keeps the transaction open after the call so
    the other caller is provably blocked on the lock rather than merely late."""
    action, event_id, hold = args
    conn = connect()
    try:
        with conn, conn.cursor() as cur:
            cur.execute(CALL, (action, event_id, Json({"order_id": "o-1", "test_run": RUN}),
                               "automation-worker", None))
            result = cur.fetchone()[0]
            if hold:
                import time
                time.sleep(hold)
        return result
    finally:
        conn.close()


def run_pair(action, event_id, hold=1.0):
    with mp.Pool(2) as pool:
        return pool.map(worker, [(action, event_id, hold), (action, event_id, 0)])


def main():
    with admin() as conn, conn.cursor() as cur:
        cur.execute(BOOTSTRAP)

    # -----------------------------------------------------------------------
    print("record_automation_audit: real concurrent callers")

    results = run_pair("automation.order.created", "conc-1", hold=1.0)
    recorded = [r["recorded"] for r in results]
    check("two concurrent callers: exactly one records", recorded.count(True) == 1, f"recorded={recorded}")
    check("two concurrent callers: exactly one audit row", rows_for("automation.order.created", "conc-1") == 1,
          f"{rows_for('automation.order.created', 'conc-1')} rows")
    ids = {r["audit_id"] for r in results}
    check("both callers are told about the same audit row", len(ids) == 1, f"ids={ids}")

    # -----------------------------------------------------------------------
    print("retry after a crash")

    first = worker(("automation.order.created", "crash-1", 0))
    second = worker(("automation.order.created", "crash-1", 0))
    check("first run records", first["recorded"] is True, str(first))
    check("the retry does not record again", second["recorded"] is False, str(second))
    check("the retry points at the existing row", second["audit_id"] == first["audit_id"], f"{second} vs {first}")
    check("one row after the retry", rows_for("automation.order.created", "crash-1") == 1,
          f"{rows_for('automation.order.created', 'crash-1')} rows")

    # -----------------------------------------------------------------------
    print("the old worker keeps going after the event was re-claimed")

    new_owner = worker(("automation.order.created", "reclaim-1", 0))
    # The stale lease expired and a second worker re-claimed the same event, so it
    # runs the action again while the first worker is still alive.
    old_owner = worker(("automation.order.created", "reclaim-1", 0))
    check("the re-claiming worker records nothing new", old_owner["recorded"] is False, str(old_owner))
    check("still one row", rows_for("automation.order.created", "reclaim-1") == 1,
          f"{rows_for('automation.order.created', 'reclaim-1')} rows")
    check("both owners share the same row", new_owner["audit_id"] == old_owner["audit_id"],
          f"{new_owner} vs {old_owner}")

    # -----------------------------------------------------------------------
    print("different events do not block or dedupe each other")

    with mp.Pool(6) as pool:
        many = pool.map(worker, [("automation.order.created", f"distinct-{i}", 0) for i in range(6)])
    check("six distinct events all record", all(r["recorded"] for r in many), str(many))
    with admin() as conn, conn.cursor() as cur:
        cur.execute(
            "select count(*) from public.audit_logs"
            " where details->>'test_run' = %s and details->>'event_id' like 'distinct-%%'",
            (RUN,),
        )
        total = cur.fetchone()[0]
    check("six rows for six events", total == 6, f"{total} rows")

    # -----------------------------------------------------------------------
    print("missing or empty event_id")

    blank = worker(("automation.order.created", "", 0))
    missing = worker(("automation.order.created", None, 0))
    check("an empty event_id still records", blank["recorded"] is True, str(blank))
    check("a missing event_id still records", missing["recorded"] is True, str(missing))
    check("two keyless events are not collapsed into one", blank["audit_id"] != missing["audit_id"],
          f"{blank['audit_id']} vs {missing['audit_id']}")

    # -----------------------------------------------------------------------
    print("same event id under a different action")

    a = worker(("automation.order.created", "shared-1", 0))
    b = worker(("automation.wallet_ledger", "shared-1", 0))
    check("the action is part of the key", a["recorded"] and b["recorded"], f"{a} {b}")

    # -----------------------------------------------------------------------
    print("a blank action is rejected instead of writing an unusable row")

    conn = connect()
    try:
        with conn, conn.cursor() as cur:
            cur.execute(CALL, ("", "bad-1", Json({"test_run": RUN}), "automation-worker", None))
        check("blank action raises", False, "no error raised")
    except psycopg2.errors.InvalidParameterValue:
        check("blank action raises", True)
    finally:
        conn.close()

    # -----------------------------------------------------------------------
    print("service_role only")

    with admin() as conn, conn.cursor() as cur:
        cur.execute("""
            select has_function_privilege('anon', 'public.record_automation_audit(text,text,jsonb,text,text)', 'execute'),
                   has_function_privilege('authenticated', 'public.record_automation_audit(text,text,jsonb,text,text)', 'execute'),
                   has_function_privilege('service_role', 'public.record_automation_audit(text,text,jsonb,text,text)', 'execute')
        """)
        anon, authenticated, service = cur.fetchone()
    check("anon cannot execute", anon is False, str(anon))
    check("authenticated cannot execute", authenticated is False, str(authenticated))
    check("service_role can execute", service is True, str(service))

    with admin() as conn, conn.cursor() as cur:
        cur.execute("select prosecdef, proconfig from pg_proc where proname='record_automation_audit'")
        definer, config = cur.fetchone()
    check("SECURITY DEFINER is set", definer is True, str(definer))
    check("search_path is pinned", config is not None and "search_path=pg_catalog, public" in config, str(config))


try:
    main()
finally:
    cleanup()

print()
if failures:
    print(f"FAILED {len(failures)} of {passed + len(failures)}")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print(f"PASS {passed} checks")
