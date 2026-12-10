#!/usr/bin/env python3
"""Generate a baseline migration for public tables that no migration creates.

The production database predates the migration ledger: `orders`, `products`,
`users`, `wallets` and ~14 other tables exist in the live project but have no
`create table` anywhere in supabase/migrations. The repo therefore cannot
rebuild a working environment, and a fresh project fails on first use.

This tool reads the live catalog through the Management API and emits
idempotent DDL for exactly those uncovered tables, so the file is a no-op
against production and a real bootstrap elsewhere.

Read-only: it only issues SELECTs against pg_catalog.

Usage:
    python3 tools/dump_baseline_schema.py --check
    python3 tools/dump_baseline_schema.py --out supabase/migrations/<file>.sql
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
LINKED = ROOT / "supabase" / ".temp" / "linked-project.json"

SKIP_TABLES = {"schema_migrations", "spatial_ref_sys"}

# Functions owned by the platform. A hosted project ships them; a bare Postgres
# must not pretend to implement them, so they are never captured here.
PLATFORM_SCHEMAS = {"auth", "storage", "vault", "realtime", "supabase_functions", "graphql", "extensions", "pgbouncer", "net"}

# Security-definer functions are the privilege boundary of the whole app. They
# are only exported when they are provably covered by a migration file.
SEARCH_RE = re.compile(r"create\s+(?:or\s+replace\s+)?function\s+(?:public\.)?\"?([a-z0-9_]+)\"?", re.IGNORECASE)

CREATE_RE = re.compile(
    r"create\s+table\s+(?:if\s+not\s+exists\s+)?(?:public\.)?\"?([a-z0-9_]+)\"?",
    re.IGNORECASE,
)
IDENT_RE = re.compile(r"[a-z_][a-z0-9_]*")
SEQ_RE = re.compile(r"nextval\('([^']+)'::regclass\)")

# Access methods that ship with Postgres itself. Anything else comes from an
# extension, whose availability a target environment may not offer.
BUILTIN_AMS = {"btree", "hash", "gist", "gin", "spgist", "brin"}


def project_ref(explicit: str | None) -> str:
    if explicit:
        return explicit
    env = os.environ.get("SUPABASE_PROJECT_REF", "").strip()
    if env:
        return env
    if LINKED.exists():
        return json.loads(LINKED.read_text())["ref"]
    sys.exit("project ref not found: pass --project-ref or set SUPABASE_PROJECT_REF")


def run_query(ref: str, sql: str) -> list[dict]:
    token = os.environ.get("SUPABASE_ACCESS_TOKEN", "").strip()
    if not token:
        sys.exit("SUPABASE_ACCESS_TOKEN is not set")
    req = urllib.request.Request(
        f"https://api.supabase.com/v1/projects/{ref}/database/query",
        data=json.dumps({"query": sql}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            return json.loads(resp.read() or b"[]")
    except urllib.error.HTTPError as exc:
        sys.exit(f"Management API {exc.code}: {exc.read()[:400].decode('utf-8', 'replace')}")


def covered_tables() -> set[str]:
    names: set[str] = set()
    for path in sorted(MIGRATIONS.glob("*.sql")):
        text = path.read_text(encoding="utf-8", errors="replace")
        names.update(m.group(1).lower() for m in CREATE_RE.finditer(text))
    return names


def covered_functions() -> set[str]:
    names: set[str] = set()
    for path in sorted(MIGRATIONS.glob("*.sql")):
        text = path.read_text(encoding="utf-8", errors="replace")
        names.update(m.group(1).lower() for m in SEARCH_RE.finditer(text))
    return names


def ident(name: str) -> str:
    return name if IDENT_RE.fullmatch(name) else f'"{name}"'


def relation(table: str) -> str:
    return f"public.{ident(table)}"


def table_of(qualified: str) -> str:
    return qualified.split(".")[-1].strip('"')


def literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def guarded_constraint(table: str, con: dict) -> str:
    return (
        "do $$ begin\n"
        f"  if not exists (select 1 from pg_constraint where conname = {literal(con['name'])} "
        f"and conrelid = '{relation(table)}'::regclass) then\n"
        f"    alter table {relation(table)} add constraint {ident(con['name'])} {con['definition']};\n"
        "  end if;\n"
        "end $$;"
    )


def column_sql(col: dict) -> str:
    piece = f"  {ident(col['column_name'])} {col['data_type']}"
    if col["generated_kind"] == "s" and col["column_default"]:
        piece += f" generated always as ({col['column_default']}) stored"
    elif col["identity_kind"] in ("a", "d"):
        kind = "always" if col["identity_kind"] == "a" else "by default"
        piece += f" generated {kind} as identity"
    elif col["column_default"] is not None:
        piece += f" default {col['column_default']}"
    if col["not_null"]:
        piece += " not null"
    return piece


def build_sql(ref: str) -> tuple[str, list[str], dict]:
    tables = run_query(
        ref,
        """
        select c.relname as name, c.relrowsecurity as rls
        from pg_class c
        join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'public' and c.relkind = 'r'
        order by c.relname
        """,
    )
    columns = run_query(
        ref,
        """
        select c.relname as table_name,
               a.attname as column_name,
               format_type(a.atttypid, a.atttypmod) as data_type,
               a.atttypid as type_oid,
               a.attnotnull as not_null,
               pg_get_expr(d.adbin, d.adrelid) as column_default,
               a.attidentity as identity_kind,
               a.attgenerated as generated_kind
        from pg_attribute a
        join pg_class c on c.oid = a.attrelid
        join pg_namespace n on n.oid = c.relnamespace
        left join pg_attrdef d on d.adrelid = a.attrelid and d.adnum = a.attnum
        where n.nspname = 'public' and c.relkind = 'r'
          and a.attnum > 0 and not a.attisdropped
        order by c.relname, a.attnum
        """,
    )
    constraints = run_query(
        ref,
        """
        select conrelid::regclass::text as table_name,
               conname as name,
               contype as kind,
               pg_get_constraintdef(oid) as definition
        from pg_constraint
        where connamespace = 'public'::regnamespace
          and contype in ('p', 'u', 'c', 'f')
        order by conrelid::regclass::text, contype, conname
        """,
    )
    indexes = run_query(
        ref,
        """
        select tablename as table_name, indexname as name, indexdef as definition
        from pg_indexes
        where schemaname = 'public'
        order by tablename, indexname
        """,
    )
    # Extensions own types and index access methods; both must be installed
    # before the DDL that references them can run.
    ext_objects = run_query(
        ref,
        """
        select 'am' as kind, am.amname as object_name, e.extname
        from pg_am am
        join pg_depend d on d.objid = am.oid and d.deptype = 'e'
        join pg_extension e on e.oid = d.refobjid
        union all
        select 'type', t.typname, e.extname
        from pg_type t
        join pg_depend d on d.objid = t.oid and d.deptype = 'e'
        join pg_extension e on e.oid = d.refobjid
        """,
    )
    am_extension = {r["object_name"]: r["extname"] for r in ext_objects if r["kind"] == "am"}
    type_extension = {r["object_name"]: r["extname"] for r in ext_objects if r["kind"] == "type"}

    functions = run_query(
        ref,
        """
        select n.nspname as schema_name,
               p.proname as name,
               pg_get_function_identity_arguments(p.oid) as args,
               p.prosecdef as security_definer,
               pg_get_functiondef(p.oid) as definition
        from pg_proc p
        join pg_namespace n on n.oid = p.pronamespace
        where n.nspname in ('public', 'private')
          and p.prokind = 'f'
          and not exists (
            select 1 from pg_depend d
            join pg_extension e on e.oid = d.refobjid
            where d.objid = p.oid and d.deptype = 'e'
          )
        order by n.nspname, p.proname, args
        """,
    )
    covered_fn = covered_functions()
    uncovered_functions = [f for f in functions if f["name"].lower() not in covered_fn]

    covered = covered_tables()
    live = [t["name"] for t in tables if t["name"] not in SKIP_TABLES]
    missing = [t for t in live if t.lower() not in covered]
    missing_set = set(missing)

    by_table: dict[str, list[dict]] = {}
    for col in columns:
        by_table.setdefault(col["table_name"], []).append(col)
    cons_by_table: dict[str, list[dict]] = {}
    for con in constraints:
        name = table_of(con["table_name"])
        if name in missing_set:
            cons_by_table.setdefault(name, []).append(con)
    idx_by_table: dict[str, list[dict]] = {}
    for idx in indexes:
        if idx["table_name"] in missing_set:
            idx_by_table.setdefault(idx["table_name"], []).append(idx)
    rls = {t["name"]: t["rls"] for t in tables}

    constraint_indexes = {
        (table, idx["name"])
        for table, items in idx_by_table.items()
        for idx in items
        if any(c["name"] == idx["name"] for c in cons_by_table.get(table, []))
    }

    out: list[str] = [
        "-- Baseline schema for tables that predate the migration ledger.",
        "--",
        "-- Generated by tools/dump_baseline_schema.py from the live catalog.",
        "-- Every statement is idempotent, so applying this to production is a no-op;",
        "-- its purpose is to let a fresh environment be built from the repo.",
        "--",
        f"-- Uncovered tables captured: {len(missing)}",
        "",
    ]

    # Extensions needed by the columns and indexes below.
    needed_extensions = sorted(
        {
            *(type_extension[c["data_type"].replace('"', "")] for t in missing for c in by_table.get(t, [])
              if c["data_type"].replace('"', "") in type_extension),
            *(am_extension[m.group(1)] for t in missing for i in idx_by_table.get(t, [])
              if (m := re.search(r"USING (\w+)", i["definition"])) and m.group(1) in am_extension),
        }
    )
    if needed_extensions:
        # A missing extension must not abort the whole migration: the tables are
        # still usable, and only the objects that need the extension are lost.
        out.append("-- Extensions used by these columns and indexes. A missing one is reported,")
        out.append("-- not fatal, so the rest of the schema still applies.")
        for ext in needed_extensions:
            out.append(
                "do $$ begin\n"
                f"  create extension if not exists {ext};\n"
                "exception when others then\n"
                f"  raise notice 'extension {ext} unavailable: %', sqlerrm;\n"
                "end $$;"
            )
        out.append("")

    # Serial columns default to nextval('...'), which fails on a fresh database
    # unless the sequence exists first.
    sequences = sorted(
        {
            m.group(1)
            for table in missing
            for col in by_table.get(table, [])
            if (m := SEQ_RE.search(col["column_default"] or ""))
        }
    )
    if sequences:
        out.append("-- Sequences referenced by serial-style defaults.")
        out.extend(f"create sequence if not exists {seq};" for seq in sequences)
        out.append("")

    for table in missing:
        cols = by_table.get(table, [])
        if not cols:
            continue
        out.append(f"create table if not exists {relation(table)} (")
        out.append(",\n".join(column_sql(col) for col in cols))
        out.append(");")
        out.append("")

    out.append("-- Constraints, guarded so re-applying is a no-op.")
    for table in missing:
        for con in cons_by_table.get(table, []):
            if con["kind"] != "f":
                out.append(guarded_constraint(table, con))
    out.append("")

    foreign_keys = [
        guarded_constraint(table, con)
        for table in missing
        for con in cons_by_table.get(table, [])
        if con["kind"] == "f"
    ]
    if foreign_keys:
        out.append("-- Foreign keys, added after every baseline table exists.")
        out.extend(foreign_keys)
        out.append("")

    index_statements = []
    skipped_indexes = []
    for table in missing:
        for idx in idx_by_table.get(table, []):
            if (table, idx["name"]) in constraint_indexes:
                continue
            definition = idx["definition"]
            used_am = re.search(r"USING (\w+)", definition)
            if used_am and used_am.group(1) not in BUILTIN_AMS:
                # An extension index needs the extension to be installable, which
                # a stock Postgres (or a bare Supabase project) cannot guarantee.
                # The index is recoverable; a failed migration is not.
                skipped_indexes.append((idx["name"], used_am.group(1)))
                continue
            if "CREATE UNIQUE INDEX" in definition:
                definition = definition.replace("CREATE UNIQUE INDEX", "CREATE UNIQUE INDEX IF NOT EXISTS", 1)
            else:
                definition = definition.replace("CREATE INDEX", "CREATE INDEX IF NOT EXISTS", 1)
            index_statements.append(f"{definition};")
    if index_statements:
        out.append("-- Indexes (constraint-backed indexes are omitted).")
        out.extend(index_statements)
        out.append("")
    if skipped_indexes:
        out.append("-- Indexes that need a non-default access method, so they are left out")
        out.append("-- here. Recreate them after installing the extension:")
        out.extend(f"--   {name}  (access method: {am})" for name, am in skipped_indexes)
        out.append("")

    rls_statements = [f"alter table {relation(t)} enable row level security;" for t in missing if rls.get(t)]
    if rls_statements:
        out.append("-- RLS is enabled here; policies and grants live in their own migrations.")
        out.extend(rls_statements)
        out.append("")

    # Functions the live project has and no migration defines. Migrations such as
    # 20260922190300 call them without creating them, so a rebuild stops there
    # unless they exist first.
    exported = [f for f in uncovered_functions if not f["security_definer"]]
    withheld = [f for f in uncovered_functions if f["security_definer"]]
    if exported:
        out.append("-- Functions present in production that no migration creates.")
        out.append("-- Captured because earlier migrations call them before defining them.")
        out.append("-- Each is replaced only where it does not already exist.")
        for fn in exported:
            qualified = f'{fn["schema_name"]}.{ident(fn["name"])}({fn["args"]})'
            out.append(
                "do $fn$ begin\n"
                f"  if to_regprocedure('{qualified}') is null then\n"
                + "".join(f"    {line}\n" for line in fn["definition"].strip().splitlines())
                + "  end if;\n"
                "end $fn$;"
            )
        out.append("")
    if withheld:
        out.append("-- Security-definer functions that no migration creates. These guard")
        out.append("-- privileged data, so they are deliberately not generated; add them to a")
        out.append("-- migration after reviewing their body:")
        out.extend(f'--   {f["schema_name"]}.{f["name"]}({f["args"]})' for f in withheld)
        out.append("")

    stats = {
        "live": len(live),
        "covered": len(live) - len(missing),
        "missing": len(missing),
        "functions_exported": len(exported),
        "functions_withheld": len(withheld),
    }
    return "\n".join(out), missing, stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-ref")
    parser.add_argument("--out", help="write the generated SQL here instead of stdout")
    parser.add_argument("--check", action="store_true", help="list uncovered tables and exit 1 if any")
    args = parser.parse_args()

    sql, missing, stats = build_sql(project_ref(args.project_ref))
    print(
        f"live tables: {stats['live']} | covered: {stats['covered']} | uncovered: {stats['missing']}",
        file=sys.stderr,
    )
    print(
        f"functions exported: {stats['functions_exported']} | withheld (security definer): "
        f"{stats['functions_withheld']}",
        file=sys.stderr,
    )

    if args.check:
        for name in missing:
            print(name)
        return 1 if missing else 0

    if args.out:
        Path(args.out).write_text(sql, encoding="utf-8")
        print(f"wrote {args.out} ({len(sql)} bytes)", file=sys.stderr)
    else:
        print(sql)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
