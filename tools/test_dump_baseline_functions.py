#!/usr/bin/env python3
"""Checks how tools/dump_baseline_schema.py captures uncovered functions.

A rebuild stopped at 20260922190300 because it calls private.assign_order_driver,
which only appears in a later migration. The baseline is generated from the live
catalog, so it is the right place to capture such functions -- but only the ones
that are safe to recreate. These checks pin that boundary without touching any
database: the catalog queries are answered from a stub.

    python3 tools/test_dump_baseline_functions.py
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "dump_baseline_schema.py"

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    if ok:
        print(f"PASS  {name}")
    else:
        print(f"FAIL  {name}" + (f"\n        {detail}" if detail else ""))
        failures.append(name)


def load_tool():
    spec = importlib.util.spec_from_file_location("dump_baseline_schema", TOOL)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


FUNCTIONS = [
    {
        "schema_name": "private",
        "name": "assign_order_driver",
        "args": "p_order_id text, p_driver_id text",
        "security_definer": False,
        "definition": "CREATE OR REPLACE FUNCTION private.assign_order_driver(p_order_id text, p_driver_id text)\n RETURNS void\n LANGUAGE sql\nAS $function$\n  select 1;\n$function$",
    },
    {
        "schema_name": "private",
        "name": "ensure_driver_profile",
        "args": "",
        "security_definer": False,
        "definition": "CREATE OR REPLACE FUNCTION private.ensure_driver_profile()\n RETURNS void\n LANGUAGE sql\nAS $function$\n  select 1;\n$function$",
    },
    {
        "schema_name": "public",
        "name": "dangerous_privileged_fn",
        "args": "p_id uuid",
        "security_definer": True,
        "definition": "CREATE OR REPLACE FUNCTION public.dangerous_privileged_fn(p_id uuid)\n RETURNS void\n LANGUAGE sql SECURITY DEFINER\nAS $function$\n  delete from public.wallets;\n$function$",
    },
    {
        # Defined by a migration, so the baseline must leave it alone.
        "schema_name": "public",
        "name": "create_order",
        "args": "p_cart jsonb",
        "security_definer": False,
        "definition": "CREATE OR REPLACE FUNCTION public.create_order(p_cart jsonb)\n RETURNS text\n LANGUAGE sql\nAS $function$\n  select 'x';\n$function$",
    },
]


def stub_catalog(tool) -> None:
    """Answer each catalog query with just enough shape for build_sql."""

    def run_query(ref: str, sql: str):
        q = " ".join(sql.split()).lower()
        if "from pg_class c" in q and "relkind = 'r'" in q and "pg_namespace n" in q:
            return [{"name": "orders", "rls": True}]
        if "from pg_attribute a" in q:
            return []
        if "from pg_constraint" in q:
            return []
        if "from pg_indexes" in q:
            return []
        if "from pg_am am" in q or "from pg_type t" in q:
            return []
        if "from pg_proc p" in q:
            return FUNCTIONS
        return []

    tool.run_query = run_query
    tool.covered_tables = lambda: {"orders"}
    tool.covered_functions = lambda: {"create_order"}


def main() -> int:
    tool = load_tool()
    stub_catalog(tool)
    sql, missing, stats = tool.build_sql("stub-ref")

    check("uncovered function is exported", "private.assign_order_driver" in sql)
    check(
        "export is guarded so an existing definition is never replaced",
        "to_regprocedure('private.assign_order_driver(p_order_id text, p_driver_id text)') is null" in sql,
        "guard clause missing",
    )
    check(
        "no-argument function is guarded too",
        "to_regprocedure('private.ensure_driver_profile()') is null" in sql,
    )
    check(
        "security-definer function body is NOT generated",
        "delete from public.wallets" not in sql,
        "a privileged body leaked into the baseline",
    )
    check(
        "security-definer function is reported instead",
        "public.dangerous_privileged_fn(p_id uuid)" in sql,
    )
    check(
        "function defined by a migration is left alone",
        "create_order" not in sql.split("-- Functions present in production")[-1],
    )
    check("stats count the export", stats["functions_exported"] == 2, f"stats={stats}")
    check("stats count the withheld", stats["functions_withheld"] == 1, f"stats={stats}")

    # The generated block must be valid SQL, so check the guard shape closely.
    guard_count = sql.count("if to_regprocedure(")
    check("one guard per exported function", guard_count == 2, f"found {guard_count} guards")

    print()
    if failures:
        print(f"{len(failures)} check(s) failed")
        return 1
    print("all baseline function checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
