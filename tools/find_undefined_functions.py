#!/usr/bin/env python3
"""Lists functions that migrations call but nothing creates.

The rebuild stops loudly when a missing function is referenced in a policy, a
constraint or an index. It does NOT stop when the reference sits inside a
PL/pgSQL body: PostgreSQL resolves those at run time. So a database can be
built, pass every test, and still be missing functions the application needs --
the failure only appears when a user hits that path.

This reports the difference between "called somewhere" and "defined anywhere",
using the built database as the source of truth for what exists.

    python3 tools/find_undefined_functions.py --psql "docker exec -i gap1 psql -U postgres -d postgres"
    python3 tools/find_undefined_functions.py            # compares migrations only
"""

from __future__ import annotations

import argparse
import collections
import pathlib
import re
import subprocess
import sys

MIGRATIONS = pathlib.Path(__file__).resolve().parent.parent / "supabase" / "migrations"

CREATE = re.compile(r"create\s+(?:or\s+replace\s+)?function\s+([a-z_][\w.]*)\s*\(", re.I)
CALL = re.compile(r"\b((?:public|private)\.)?([a-z_][\w]{3,})\s*\(", re.I)

# Only the two application schemas matter; anything else is platform or a type
# constructor and is not something the repo is expected to define.
APP_SCHEMA = re.compile(r"^(public|private)\.", re.I)

# SQL keywords, operators and builtins that the CALL pattern would otherwise
# report as missing functions.
NOT_A_FUNCTION = {
    "and", "or", "not", "case", "when", "then", "else", "end", "if", "elsif",
    "from", "where", "select", "values", "into", "using", "set", "return",
    "returns", "raise", "perform", "execute", "declare", "begin", "loop",
    "foreach", "exists", "table", "conflict", "constraint", "index", "trigger",
    "policy", "view", "check", "primary", "foreign", "references", "unique",
    "default", "null", "true", "false", "cast", "interval", "over", "partition",
    "conflict", "do", "nothing", "update", "delete", "insert", "with",
    "coalesce", "nullif", "greatest", "least", "now", "trim", "btrim", "upper",
    "lower", "length", "replace", "left", "right", "substr", "substring",
    "to_jsonb", "to_char", "to_date", "to_timestamp", "jsonb_build_object",
    "json_build_object", "array_agg", "array_append", "string_agg", "count",
    "sum", "min", "max", "avg", "round", "abs", "ceil", "floor", "date_trunc",
    "generate_series", "gen_random_uuid", "random", "digest", "crypt",
    "current_setting", "set_config", "row_to_json", "jsonb_agg", "unnest",
    "format", "concat", "position", "split_part", "md5", "encode", "decode",
    "isnull", "text", "numeric", "jsonb", "uuid", "boolean", "integer", "bigint",
}


def scan():
    created: set[str] = set()
    calls: dict[str, set[str]] = collections.defaultdict(set)
    relations: set[str] = set()

    files = sorted(MIGRATIONS.glob("*.sql"))
    texts = {f.name: f.read_text(errors="replace") for f in files}

    for text in texts.values():
        for m in CREATE.finditer(text):
            created.add(m.group(1).lower().split(".")[-1])
        # Tables and views share the name space with the CALL pattern.
        for m in re.finditer(r"create\s+(?:or\s+replace\s+)?(?:table|view|materialized\s+view)\s+(?:if\s+not\s+exists\s+)?([a-z_][\w.]*)", text, re.I):
            relations.add(m.group(1).lower().split(".")[-1])

    for name, text in texts.items():
        for m in CALL.finditer(text):
            schema = (m.group(1) or "").rstrip(".").lower()
            fn = m.group(2).lower()
            if schema and not APP_SCHEMA.match(f"{schema}."):
                continue
            if fn in NOT_A_FUNCTION or fn in relations:
                continue
            calls[f"{schema}.{fn}" if schema else fn].add(name)

    return created, calls


def live_functions(psql: str) -> set[str]:
    out = subprocess.run(
        [*psql.split(), "-tAc", "select distinct proname from pg_proc"],
        capture_output=True, text=True, check=True,
    ).stdout
    return {line.strip() for line in out.splitlines() if line.strip()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--psql", help="psql command for a built database; omit to compare migrations only")
    parser.add_argument("--all", action="store_true", help="show candidates that do exist as well")
    parser.add_argument(
        "--include-bare",
        action="store_true",
        help="also report unqualified names; these match prose in comments and are noisy",
    )
    args = parser.parse_args()

    created, calls = scan()
    absent = {k: v for k, v in calls.items() if k.split(".")[-1] not in created}
    if not args.include_bare:
        # A qualified reference such as public.foo() can only be a function call.
        absent = {k: v for k, v in absent.items() if "." in k}

    if args.psql:
        known = live_functions(args.psql)
        absent = {k: v for k, v in absent.items() if k.split(".")[-1] not in known}
        print(f"functions in the built database: {len(known)}", file=sys.stderr)
    else:
        print(f"functions created by migrations: {len(created)}", file=sys.stderr)

    print(f"called but never defined: {len(absent)}", file=sys.stderr)
    for name, files in sorted(absent.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        print(f"{name}\t{len(files)}\t{','.join(sorted(files))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
