#!/usr/bin/env python3
"""Report why the commerce, wallet and push tables are empty. Read-only.

The platform looked "broken" because payment_providers, wallet_deposits,
device_tokens and private.push_dispatch_config had no rows. Counting rows says
nothing about the cause, so this prints, for each table: what writes it, whether
row level security and grants allow that write, and which prerequisite is
missing.

Every statement here is a SELECT. The tool refuses anything else, so it cannot
change production even if a query is edited carelessly.

Usage:
    SUPABASE_ACCESS_TOKEN=sbp_... python3 tools/diagnose_empty_tables.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

API_PATH = "/v1/projects/{ref}/database/query"
DEFAULT_REF = "esvljorjykzgrpnrxnma"


def api_url(ref: str) -> str:
    # Read the base at call time: a module-level constant would freeze the
    # default and silently ignore SUPABASE_API_BASE set after import.
    base = os.environ.get("SUPABASE_API_BASE", "https://api.supabase.com").rstrip("/")
    return base + API_PATH.format(ref=ref)

# One row per table we care about. `writer` is the code path that should fill it;
# it is documentation for the report, not something the database can check.
TABLES = [
    ("public", "payment_providers", "payment-gateway reads env vars, no writer"),
    ("public", "wallet_deposits", "rpc wallet_deposit_create <- WalletDepositPage"),
    ("public", "master_bank_accounts", "seed only, no UI creates accounts"),
    ("public", "device_tokens", "PushService.register, needs tokenProvider"),
    ("private", "push_dispatch_config", "seed only, read by push-dispatch"),
    ("public", "orders", "rpc create_order / create_pending_order"),
    ("public", "stores", "merchant onboarding"),
    ("public", "products", "catalog import"),
    ("public", "users", "auth_service upsert"),
]

# Tables whose emptiness only matters if a prerequisite is also empty.
PREREQUISITES = [
    ("public.wallet_deposits", "public.master_bank_accounts", "a customer has no account to transfer to"),
    ("public.device_tokens", "public.users", "no signed-in user to attach a token to"),
]


class ApiError(RuntimeError):
    pass


def assert_read_only(sql: str) -> None:
    """Reject anything that is not a plain SELECT.

    A read-only tool is only trustworthy if it enforces that itself; the token
    it runs with can write.
    """
    body = sql.strip().lower()
    if not body.startswith("select"):
        raise ValueError(f"refusing to run a non-SELECT statement: {sql[:60]!r}")
    for forbidden in ("insert ", "update ", "delete ", "alter ", "drop ", "create ", "grant ", "revoke "):
        if forbidden in body:
            raise ValueError(f"refusing to run a statement containing {forbidden.strip()!r}")


def run_sql(token: str, ref: str, sql: str) -> list[dict]:
    assert_read_only(sql)
    req = urllib.request.Request(
        api_url(ref),
        data=json.dumps({"query": sql}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = resp.read().decode()
    except urllib.error.HTTPError as exc:
        raise ApiError(f"HTTP {exc.code}: {exc.read().decode()[:400]}") from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"network: {exc.reason}") from exc
    return json.loads(body) if body.strip() else []


def counts(token: str, ref: str) -> dict[str, int]:
    """Row count per table, in one query so the report is a single snapshot.

    A table that does not exist must not abort the whole report: production has
    drifted from the repo before (public.profiles was assumed and absent), and
    one bad name would hide every other answer. to_regclass returns null instead
    of raising, and the caller reports the table as missing.
    """
    parts = []
    for schema, table, _ in TABLES:
        qualified = f"{schema}.{table}"
        parts.append(
            f"select '{qualified}' as name, "
            f"case when to_regclass('{qualified}') is null then null "
            f"else (select count(*) from {qualified}) end as n"
        )
    rows = run_sql(token, ref, " union all ".join(parts))
    return {r["name"]: (-1 if r["n"] is None else int(r["n"])) for r in rows}


def rls_state(token: str, ref: str) -> dict[str, dict]:
    """Whether RLS is on, and how many policies exist per table."""
    names = ", ".join(f"'{s}.{t}'" for s, t, _ in TABLES)
    sql = (
        "select c.relnamespace::regnamespace::text || '.' || c.relname as name, "
        "c.relrowsecurity as rls, "
        "(select count(*) from pg_policy p where p.polrelid = c.oid) as policies, "
        "c.relacl::text as acl "
        "from pg_class c "
        f"where c.relnamespace::regnamespace::text || '.' || c.relname in ({names}) "
        "order by 1"
    )
    return {r["name"]: r for r in run_sql(token, ref, sql)}


def table_grants(token: str, ref: str) -> dict[str, list[str]]:
    """Which roles hold INSERT on each table. Empty means nobody can write."""
    names = ", ".join(f"'{s}.{t}'" for s, t, _ in TABLES)
    sql = (
        "select table_schema || '.' || table_name as name, grantee, privilege_type "
        "from information_schema.role_table_grants "
        f"where table_schema || '.' || table_name in ({names}) "
        "and privilege_type = 'INSERT' and grantee in ('anon','authenticated','service_role') "
        "order by 1, 2"
    )
    out: dict[str, list[str]] = {}
    for row in run_sql(token, ref, sql):
        out.setdefault(row["name"], []).append(row["grantee"])
    return out


def order_breakdown(token: str, ref: str) -> list[dict]:
    """Status counts, so 'four orders, all cancelled' can be explained."""
    sql = (
        "select status, count(*) as n, "
        "min(created_at)::date as first_seen, max(created_at)::date as last_seen "
        "from public.orders group by status order by n desc"
    )
    return run_sql(token, ref, sql)


def verdict(table: str, count: int, rls: dict | None, grants: list[str], prerequisites: dict[str, int]) -> str:
    """Explain an empty table using database facts only.

    Code-side causes (no caller, an unassigned provider) cannot be seen from
    SQL, so they are reported separately rather than guessed here. Order
    matters: a missing prerequisite explains the emptiness better than a grant
    that was never used.
    """
    if count == -1:
        return "missing: table does not exist in this database"
    if count > 0:
        return "ok: has rows"
    for target, source, _ in PREREQUISITES:
        if target == table and prerequisites.get(source, 0) == 0:
            return f"blocked: prerequisite {source} is empty"
    if grants == []:
        return "blocked: no role holds INSERT"
    if rls and rls.get("rls") and int(rls.get("policies") or 0) == 0:
        return "blocked: RLS is on with no policy"
    return "writable, never exercised"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default=os.environ.get("SUPABASE_PROJECT_REF", DEFAULT_REF))
    args = parser.parse_args(argv)

    token = os.environ.get("SUPABASE_ACCESS_TOKEN", "")
    if not token:
        print("::error::SUPABASE_ACCESS_TOKEN is not set.", file=sys.stderr)
        return 2

    try:
        row_counts = counts(token, args.ref)
        rls = rls_state(token, args.ref)
        grants = table_grants(token, args.ref)
    except ApiError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    print(f"{'table':38} {'rows':>6}  {'rls':4} {'pol':>3}  writers      verdict")
    print("-" * 110)
    for schema, table, writer in TABLES:
        name = f"{schema}.{table}"
        count = row_counts.get(name, -1)
        shown = "absent" if count == -1 else str(count)
        state = rls.get(name) or {}
        writers = ",".join(grants.get(name, [])) or "-"
        print(
            f"{name:38} {shown:>6}  {('on' if state.get('rls') else 'off'):4} "
            f"{int(state.get('policies') or 0):3}  {writers:12} "
            f"{verdict(name, count, state, grants.get(name, []), row_counts)}"
        )

    print()
    print("orders by status:")
    try:
        for row in order_breakdown(token, args.ref):
            print(f"  {str(row['status']):22} {int(row['n']):4}  {row['first_seen']} .. {row['last_seen']}")
    except ApiError as exc:
        print(f"  unavailable: {exc}")

    print()
    print("writer paths expected by the code:")
    for schema, table, writer in TABLES:
        print(f"  {schema}.{table:26} {writer}")

    empty = [n for n, c in row_counts.items() if c == 0]
    print()
    print(f"empty: {len(empty)} of {len(TABLES)} tables" + (f" -> {', '.join(sorted(empty))}" if empty else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
