#!/usr/bin/env python3
"""Read-only schema audit against the live project.

Answers the questions a migration review cannot answer from the repo alone:
which tables exist in production, which of them any migration creates, the
real source of functions the chain calls but never creates, and the actual
RLS/privilege state of the wallet and payment objects.

Only SELECTs against pg_catalog and information_schema. Nothing is written.

Usage:
    python3 tools/audit_schema.py --tables
    python3 tools/audit_schema.py --functions adjust_product_inventory wallet_credit
    python3 tools/audit_schema.py --security
    python3 tools/audit_schema.py --all
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "supabase" / "migrations"
BASELINE = MIGRATIONS / "20261204000000_baseline_core_schema_v1.sql"

CREATE_RE = re.compile(
    r"create\s+table\s+(?:if\s+not\s+exists\s+)?(?:public\.)?\"?([a-z0-9_]+)\"?",
    re.IGNORECASE,
)

WALLET_TABLES = (
    "wallets", "wallet_transactions", "wallet_ledger", "wallet_operations",
    "wallet_deposits", "wallet_withdrawals", "payments", "payment_providers",
    "settlements", "invoices", "payouts",
)


def project_ref() -> str:
    ref = os.environ.get("SUPABASE_PROJECT_REF", "").strip()
    if not ref:
        sys.exit("SUPABASE_PROJECT_REF is not set")
    return ref


def run_query(sql: str) -> list[dict]:
    token = os.environ.get("SUPABASE_ACCESS_TOKEN", "").strip()
    if not token:
        sys.exit("SUPABASE_ACCESS_TOKEN is not set")
    req = urllib.request.Request(
        f"https://api.supabase.com/v1/projects/{project_ref()}/database/query",
        data=json.dumps({"query": sql}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read() or b"[]")
    except urllib.error.HTTPError as exc:
        sys.exit(f"Management API {exc.code}: {exc.read()[:400].decode('utf-8', 'replace')}")


def repo_tables() -> tuple[set[str], set[str]]:
    """Tables created by any migration, and the subset created by the baseline."""
    all_created: set[str] = set()
    for path in MIGRATIONS.glob("*.sql"):
        text = path.read_text(encoding="utf-8", errors="replace")
        all_created.update(m.group(1).lower() for m in CREATE_RE.finditer(text))
    base = {m.group(1).lower() for m in CREATE_RE.finditer(
        BASELINE.read_text(encoding="utf-8", errors="replace"))} if BASELINE.exists() else set()
    return all_created, base


def audit_tables() -> None:
    rows = run_query(
        "select table_name from information_schema.tables "
        "where table_schema = 'public' and table_type = 'BASE TABLE' order by 1"
    )
    live = {r["table_name"] for r in rows}
    created, baseline = repo_tables()
    uncovered = sorted(live - created)
    print("=== TABLE COUNTS ===")
    print(f"live production tables (public, BASE TABLE) : {len(live)}")
    print(f"tables created by ANY migration             : {len(live & created)} of {len(live)}")
    print(f"tables created by the baseline file         : {len(live & baseline)}")
    print(f"live tables NO migration creates            : {len(uncovered)}")
    print()
    print("--- live tables that no migration creates ---")
    for name in uncovered:
        print(f"  {name}")
    print()
    orphan_baseline = sorted(baseline - live)
    if orphan_baseline:
        print("--- baseline creates but production lacks (drift) ---")
        for name in orphan_baseline:
            print(f"  {name}")


def audit_functions(names: list[str]) -> None:
    wanted = ",".join("'" + n.replace("'", "''") + "'" for n in names)
    rows = run_query(
        "select n.nspname, p.proname, pg_get_function_identity_arguments(p.oid) as args, "
        "p.prosecdef as security_definer, p.provolatile, p.proisstrict, "
        "array_to_string(coalesce(p.proconfig, '{}'), ',') as config, "
        "pg_get_userbyid(p.proowner) as owner, l.lanname, "
        "coalesce(array_to_string(p.proacl, ','), '(default)') as acl, "
        "pg_get_functiondef(p.oid) as definition "
        "from pg_proc p join pg_namespace n on n.oid = p.pronamespace "
        "join pg_language l on l.oid = p.prolang "
        f"where p.proname in ({wanted}) and n.nspname in ('public','private') "
        "order by 1, 2, 3"
    )
    for r in rows:
        print(f"--- {r['nspname']}.{r['proname']}({r['args']})")
        print(f"    language      : {r['lanname']}")
        print(f"    security      : {'DEFINER' if r['security_definer'] else 'INVOKER'}")
        print(f"    volatility    : {r['provolatile']}")
        print(f"    search_path   : {r['config'] or '(not set)'}")
        print(f"    owner         : {r['owner']}")
        print(f"    acl           : {r['acl']}")
        print()
        print(r["definition"].rstrip())
        print()


def audit_security() -> None:
    inlist = ",".join(f"'{t}'" for t in WALLET_TABLES)
    rows = run_query(
        "select c.relname, c.relrowsecurity, c.relforcerowsecurity, "
        "(select count(*) from pg_policy p where p.polrelid = c.oid) as policies "
        "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        f"where n.nspname = 'public' and c.relkind = 'r' and c.relname in ({inlist}) order by 1"
    )
    print("=== RLS STATE (wallet + payments) ===")
    for r in rows:
        flag = "ON " if r["relrowsecurity"] else "OFF"
        print(f"  {r['relname']:<24} rls={flag} force={str(r['relforcerowsecurity']):<5} policies={r['policies']}")
    missing = [t for t in WALLET_TABLES if t not in {r["relname"] for r in rows}]
    if missing:
        print(f"  (absent from production: {', '.join(missing)})")

    print()
    print("=== TABLE GRANTS (wallet + payments) ===")
    grants = run_query(
        "select table_name, grantee, string_agg(distinct privilege_type, ',' order by privilege_type) as privs "
        "from information_schema.role_table_grants "
        f"where table_schema = 'public' and table_name in ({inlist}) "
        "and grantee in ('anon','authenticated','service_role','PUBLIC') "
        "group by 1, 2 order by 1, 2"
    )
    for g in grants:
        print(f"  {g['table_name']:<24} {g['grantee']:<14} {g['privs']}")

    print()
    print("=== FUNCTION EXECUTE GRANTS (SECURITY DEFINER in public/private) ===")
    fns = run_query(
        "select n.nspname, p.proname, pg_get_function_identity_arguments(p.oid) as args, "
        "coalesce(array_to_string(p.proacl, ', '), '(default: PUBLIC can execute)') as acl "
        "from pg_proc p join pg_namespace n on n.oid = p.pronamespace "
        "where p.prosecdef and n.nspname in ('public','private') "
        "order by 1, 2"
    )
    open_to_all = [f for f in fns if "default" in f["acl"] or "=X/" in f["acl"]]
    print(f"  security definer functions total : {len(fns)}")
    print(f"  executable by PUBLIC (no revoke) : {len(open_to_all)}")
    for f in open_to_all:
        print(f"    {f['nspname']}.{f['proname']}({f['args']})")

    print()
    print("=== SECURITY DEFINER WITH UNSAFE search_path ===")
    rows2 = run_query(
        "select n.nspname, p.proname, "
        "coalesce(array_to_string(p.proconfig, ','), '(not set)') as config "
        "from pg_proc p join pg_namespace n on n.oid = p.pronamespace "
        "where p.prosecdef and n.nspname in ('public','private') "
        "and (p.proconfig is null or not exists ("
        "  select 1 from unnest(p.proconfig) c where c like 'search_path=%')) "
        "order by 1, 2"
    )
    if not rows2:
        print("  none: every SECURITY DEFINER function pins search_path")
    for r in rows2:
        print(f"    {r['nspname']}.{r['proname']}  {r['config']}")

    print()
    print("=== PUBLIC SCHEMA CREATE PRIVILEGE (search_path hijack surface) ===")
    rows3 = run_query(
        "select r.rolname, has_schema_privilege(r.rolname, 'public', 'CREATE') as can_create "
        "from pg_roles r where r.rolname in ('anon','authenticated','service_role','postgres') order by 1"
    )
    for r in rows3:
        print(f"  {r['rolname']:<14} CREATE on public = {r['can_create']}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tables", action="store_true")
    ap.add_argument("--functions", nargs="+", metavar="NAME")
    ap.add_argument("--security", action="store_true")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()

    if not (args.tables or args.functions or args.security or args.all):
        ap.error("choose at least one of --tables, --functions, --security, --all")

    if args.all or args.tables:
        audit_tables()
        print()
    if args.all or args.functions:
        audit_functions(args.functions or [
            "current_user_uid", "create_support_thread", "adjust_product_inventory",
            "rls_auto_enable", "wallet_credit",
        ])
    if args.all or args.security:
        audit_security()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
