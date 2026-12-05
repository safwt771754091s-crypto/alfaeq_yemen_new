"""Make the Supabase CLI's migration ledger match this repository.

`Supabase Preview` runs the Supabase CLI, which compares
`supabase_migrations.schema_migrations` with `supabase/migrations`. Its
`FindPendingMigrations` walks both sorted lists and reports every remote version
it cannot pair with a local file:

    Remote migration versions not found in local migrations directory.

The repository grew a second ledger (`public.schema_migrations`, written by
tools/apply_migrations.py) and the files were renumbered by hand, so the CLI
ledger drifted: 98 rows, 86 of them with no local file.

The plan, in one transaction:

  * delete every ledger row whose version has no local file (the ghosts). This
    removes a record, never an applied migration.
  * insert a row for every local version the ledger is missing, but only when
    `public.schema_migrations` also records that file. Both ledgers agreeing is
    the only evidence available without re-running SQL, so a version that only
    one of them knows about is reported and left alone.

`--apply` is required. The default prints the plan and writes nothing.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request

API = os.environ.get("SUPABASE_API_BASE", "https://api.supabase.com")
DEFAULT_REF = "ajcfgophiqhbblanwmtt"
MIGRATIONS = pathlib.Path("supabase/migrations")
VERSION_RE = re.compile(r"^([0-9]+)_(.*)\.sql$")

CLI_LEDGER = "supabase_migrations.schema_migrations"
OUR_LEDGER = "public.schema_migrations"


def run_sql(token: str, ref: str, sql: str) -> list[dict]:
    request = urllib.request.Request(
        f"{API}/v1/projects/{ref}/database/query",
        data=json.dumps({"query": sql}).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        body = error.read().decode(errors="replace")[:400]
        raise SystemExit(f"::error::Management API {error.code}: {body}")


def local_versions() -> dict[str, list[str]]:
    """version -> file names, for every file the CLI would load."""
    versions: dict[str, list[str]] = {}
    for path in sorted(MIGRATIONS.glob("*.sql")):
        match = VERSION_RE.match(path.name)
        if not match:
            raise SystemExit(f"::error::{path.name} does not match <version>_<name>.sql")
        versions.setdefault(match.group(1), []).append(path.name)
    if not versions:
        raise SystemExit("::error::no migration files found")
    return versions


def cli_rows(token: str, ref: str) -> list[dict]:
    exists = run_sql(token, ref, f"select to_regclass('{CLI_LEDGER}') is not null as ok")
    if not exists[0]["ok"]:
        return []
    return run_sql(token, ref, f"select version, name from {CLI_LEDGER} order by version")


def our_files(token: str, ref: str) -> set[str]:
    exists = run_sql(token, ref, f"select to_regclass('{OUR_LEDGER}') is not null as ok")
    if not exists[0]["ok"]:
        return set()
    rows = run_sql(token, ref, f"select filename from {OUR_LEDGER}")
    # Our ledger stores the path, e.g. "supabase/migrations/2026..._x.sql".
    return {str(row["filename"]) for row in rows}


def plan_our_remap(ours: set[str], local: dict[str, list[str]]) -> list[tuple[str, str]]:
    """Paths in our ledger whose file was renamed, paired with the new path.

    A renumbered migration keeps its name, so the name identifies it. Our ledger
    keys on the path, so without this the renumbered file would look unapplied
    and be run again.
    """
    paths = {f"supabase/migrations/{name}": name for names in local.values() for name in names}
    by_name = {VERSION_RE.match(name).group(2): path for path, name in paths.items()}
    remap = []
    for path in sorted(ours - set(paths)):
        name = path.rsplit("/", 1)[-1]
        match = VERSION_RE.match(name)
        if match and match.group(2) in by_name:
            remap.append((path, by_name[match.group(2)]))
    return remap


def build_plan(local: dict[str, list[str]], remote: dict[str, str], ours: set[str]) -> dict:
    # A local file name maps to its version. Iterate the dict items, not the key.
    by_name: dict[str, str] = {
        VERSION_RE.match(name).group(2): version
        for version, names in local.items()
        for name in names
    }

    drop = sorted(set(remote) - set(local))
    renamed = [(v, remote[v], by_name[remote[v]]) for v in drop if remote[v] in by_name]
    unrecorded = [(v, remote[v]) for v in drop if remote[v] not in by_name]

    insert = []
    unverified = []
    # A renumbered file is still the same migration, so its old path is evidence.
    remap = plan_our_remap(ours, local)
    evidence = ours | {new for _, new in remap}
    for version in sorted(set(local) - set(remote)):
        files = local[version]
        # Both ledgers must agree before we call a migration applied.
        if all(f"supabase/migrations/{name}" in evidence for name in files):
            insert.append(version)
        else:
            unverified.append(version)

    return {
        "drop": drop,
        "renamed": renamed,
        "unrecorded": unrecorded,
        "insert": insert,
        "unverified": unverified,
        "duplicates": {v: n for v, n in local.items() if len(n) > 1},
        "ahead": sorted(v for v in remote if v > max(local)),
        "names": {v: local[v][0][len(v) + 1 : -4] for v in insert},
        "remap": remap,
    }


def print_plan(plan: dict, local: dict[str, list[str]], remote: dict[str, str]) -> None:
    print(f"Local files: {sum(len(v) for v in local.values())}")
    print(f"Local versions: {len(local)}")
    print(f"CLI ledger rows: {len(remote)}")
    print(f"Rows after the plan: {len(remote) - len(plan['drop']) + len(plan['insert'])}")

    print(f"\n--- rows to insert (both ledgers agree): {len(plan['insert'])} ---")
    for version in plan["insert"]:
        print(f"  {version}  {', '.join(local[version])}")
    if not plan["insert"]:
        print("  none")

    print(f"\n--- rows to delete (no local file): {len(plan['drop'])} ---")
    for version, name, local_version in plan["renamed"]:
        print(f"  {version}  {name}  [renamed, local version {local_version}]")
    for version, name in plan["unrecorded"]:
        print(f"  {version}  {name}  [not in repo]")
    if not plan["drop"]:
        print("  none")

    if plan["unverified"]:
        print(f"\n--- local versions with no row in {OUR_LEDGER}: {len(plan['unverified'])} ---")
        print("  Not inserted: nothing in the database says they ran.")
        for version in plan["unverified"]:
            print(f"  {version}  {', '.join(local[version])}")

    if plan["remap"]:
        print(f"\n--- rows to renumber in {OUR_LEDGER} (file renamed): {len(plan['remap'])} ---")
        for old, new in plan["remap"]:
            print(f"  {old} -> {new.rsplit('/', 1)[-1]}")

    if plan["duplicates"]:
        print(f"\n--- duplicate versions, the CLI keeps both: {len(plan['duplicates'])} ---")
        for version, names in sorted(plan["duplicates"].items()):
            print(f"  {version}  {', '.join(names)}")

    if plan["ahead"]:
        print(f"\n--- ledger versions newer than every local file: {len(plan['ahead'])} ---")
        for version in plan["ahead"]:
            print(f"  {version}")


def apply_plan(token: str, ref: str, plan: dict) -> None:
    statements = [
        "begin",
        "create schema if not exists supabase_migrations",
        f"create table if not exists {CLI_LEDGER} (version text not null primary key)",
        f"alter table {CLI_LEDGER} add column if not exists statements text[]",
        f"alter table {CLI_LEDGER} add column if not exists name text",
    ]
    for version in plan["insert"]:
        name = _escape(plan["names"][version])
        statements.append(
            f"insert into {CLI_LEDGER} (version, name, statements) values "
            f"('{version}', '{name}', '{{}}') on conflict (version) do nothing"
        )
    if plan["drop"]:
        quoted = ", ".join(f"'{v}'" for v in plan["drop"])
        statements.append(f"delete from {CLI_LEDGER} where version in ({quoted})")
    for old, new in plan["remap"]:
        statements.append(
            f"update {OUR_LEDGER} set filename = '{_escape(new)}' where filename = '{_escape(old)}'"
        )
    statements.append("commit")

    run_sql(token, ref, ";\n".join(statements))
    print(
        f"\nApplied: {len(plan['insert'])} inserted, {len(plan['drop'])} deleted, "
        f"{len(plan['remap'])} renumbered."
    )


def _escape(value: str) -> str:
    return value.replace("'", "''")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the plan; default is a dry run")
    parser.add_argument("--ref", default=os.environ.get("SUPABASE_PROJECT_REF", DEFAULT_REF))
    args = parser.parse_args()

    token = os.environ.get("SUPABASE_ACCESS_TOKEN", "")
    if not token:
        raise SystemExit("::error::SUPABASE_ACCESS_TOKEN is not set")

    local = local_versions()
    remote = {str(r["version"]): (r.get("name") or "") for r in cli_rows(token, args.ref)}
    ours = our_files(token, args.ref)
    plan = build_plan(local, remote, ours)

    print_plan(plan, local, remote)

    if plan["ahead"]:
        print(
            "\n::error::Refusing to apply: the ledger holds versions newer than every "
            "local file, so this checkout is behind production."
        )
        return 1

    if not args.apply:
        print("\nDry run. Re-run with --apply to write this plan.")
        return 0

    apply_plan(token, args.ref, plan)

    after = build_plan(
        local,
        {str(r["version"]): (r.get("name") or "") for r in cli_rows(token, args.ref)},
        our_files(token, args.ref),
    )
    if after["drop"] or after["insert"]:
        print(
            f"::error::ledger still differs: {len(after['insert'])} to insert, "
            f"{len(after['drop'])} to delete"
        )
        return 1
    print("Ledger matches the repository.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
