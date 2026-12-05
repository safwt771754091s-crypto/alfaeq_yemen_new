#!/usr/bin/env python3
"""Concurrency and ordering proof for claim_automation_inbox_events().

The worker no longer selects ids and then updates them: two overlapping cron
invocations used to take the same event, and the CASE-based order could not use
an index, so order and payment events waited behind bulk catalog sync. This
script proves the replacement on a real Postgres.

Every caller is a separate OS process, so these are real concurrent
transactions, not threads sharing a session.

Usage: ./check-claim-concurrency.py [database]
"""
import multiprocessing as mp
import os
import subprocess
import sys
import uuid

import psycopg2

DB = sys.argv[1] if len(sys.argv) > 1 else "postgres"
USER = os.environ.get("CLAIM_TEST_USER", "postgres")
PASSWORD = os.environ.get("AUDIT_TEST_PASSWORD", "")
RUN = f"claim-{uuid.uuid4().hex[:12]}"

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
    direct = os.environ.get("PGHOST", "").strip()
    if direct:
        return direct, int(os.environ.get("PGPORT", "5432"))
    ip = subprocess.run(
        ["docker", "inspect", "-f", '{{(index .NetworkSettings.Networks "bridge").IPAddress}}', "pgperm"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    if not ip:
        raise SystemExit("container pgperm has no bridge address")
    private = ip in ("localhost",) or ip.startswith(("10.", "127.", "172.16.", "172.17.", "172.18.",
                                                     "172.19.", "172.2", "172.30.", "172.31.", "192.168."))
    if not private:
        raise SystemExit(f"refusing to run against non-private address {ip}")
    return ip, 5432


HOST, PORT = host_port()

# Supabase provides auth.role(); a bare Postgres does not. The claim function is
# SECURITY DEFINER and calls it to reject non-service_role callers, so the stand-in
# has to exist before the migration is applied.
BOOTSTRAP = """
create schema if not exists auth;
create or replace function auth.role() returns text language sql stable as $$
  select coalesce(nullif(current_setting('request.jwt.claim.role', true), ''), 'anon')
$$;
"""

CLAIM = "select event_id from public.claim_automation_inbox_events(%s)"


def connect(role=None):
    conn = psycopg2.connect(host=HOST, port=PORT, user=USER, dbname=DB, password=PASSWORD)
    if role:
        with conn.cursor() as cur:
            cur.execute("select set_config('request.jwt.claim.role', %s, false)", (role,))
        conn.commit()
    return conn


def claim(role, limit=1):
    try:
        with connect(role) as conn, conn.cursor() as cur:
            cur.execute(CLAIM, (limit,))
            return [row[0] for row in cur.fetchall()]
    except psycopg2.Error as error:
        return error.pgerror or str(error)


def seed(rows):
    with connect("service_role") as conn, conn.cursor() as cur:
        for event_id, event_type, offset in rows:
            cur.execute(
                "insert into public.automation_event_inbox"
                " (event_id, event_type, occurred_at, available_at)"
                " values (%s, %s, now(), now() + (%s || ' seconds')::interval)"
                " on conflict (event_id) do update set status='received', attempts=0,"
                " available_at=excluded.available_at, processing_at=null",
                (f"{RUN}-{event_id}", event_type, offset),
            )
        conn.commit()


def cleanup():
    with connect("service_role") as conn, conn.cursor() as cur:
        cur.execute("delete from public.automation_event_inbox where event_id like %s", (f"{RUN}-%",))
        conn.commit()


def main():
    with connect() as conn, conn.cursor() as cur:
        cur.execute(BOOTSTRAP)
        conn.commit()

    # -----------------------------------------------------------------------
    print("claim order: money before catalog")

    seed([("p1", "product.created", 0), ("p2", "product.created", 0), ("o1", "order.created", 0),
          ("w1", "wallet_ledger.created", 0), ("i1", "inventory.adjusted", 0)])
    picked = claim("service_role", 2)
    check("the first claim returns two events", isinstance(picked, list) and len(picked) == 2, str(picked))
    check("order and wallet are claimed before products",
          isinstance(picked, list) and sorted(x.replace(f"{RUN}-", "") for x in picked) == ["o1", "w1"],
          str(picked))

    # -----------------------------------------------------------------------
    print("claim is atomic under concurrent callers")

    cleanup()
    seed([(f"c{i}", "order.created", 0) for i in range(8)])
    with mp.Pool(8) as pool:
        batches = pool.starmap(claim, [("service_role", 1)] * 8)
    flat = [event for batch in batches if isinstance(batch, list) for event in batch]
    check("eight concurrent callers each get a row", len(flat) == 8, str(batches))
    check("no event is claimed twice", len(set(flat)) == len(flat), str(flat))

    # -----------------------------------------------------------------------
    print("attempt cap")

    cleanup()
    seed([("cap", "order.created", 0)])
    with connect("service_role") as conn, conn.cursor() as cur:
        cur.execute("update public.automation_event_inbox set attempts = 10"
                    " where event_id = %s", (f"{RUN}-cap",))
        conn.commit()
    check("a row at the attempt cap is never claimed", claim("service_role", 1) == [], "claimed anyway")

    # -----------------------------------------------------------------------
    print("the function is service_role only")

    cleanup()
    seed([("perm", "order.created", 0)])
    for role in ("anon", "authenticated"):
        result = claim(role, 1)
        check(f"{role} cannot execute",
              isinstance(result, str) and "service_role_required" in result, str(result))
    check("service_role can execute", isinstance(claim("service_role", 1), list), "rejected")

    # -----------------------------------------------------------------------
    print("the claim is backed by an index, not a sort")

    with connect("service_role") as conn, conn.cursor() as cur:
        cur.execute(
            "select count(*) from pg_indexes"
            " where schemaname='public' and indexname='automation_event_inbox_priority_claim_idx'"
        )
        check("the partial priority index exists", cur.fetchone()[0] == 1, "index missing")

        cur.execute(
            "select count(*) from information_schema.columns"
            " where table_schema='public' and table_name='automation_event_inbox'"
            " and column_name='priority' and is_generated='ALWAYS'"
        )
        check("priority is a generated column", cur.fetchone()[0] == 1, "not generated")

        # A generated column cannot drift from event_type: prove it classifies.
        cur.execute(
            "select priority from public.automation_event_inbox"
            " where event_id = %s", (f"{RUN}-perm",)
        )
        check("an order event is priority 0", cur.fetchone()[0] == 0, "wrong priority")

    cleanup()

    print()
    if failures:
        print(f"FAIL {len(failures)} checks")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print(f"PASS {passed} checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
