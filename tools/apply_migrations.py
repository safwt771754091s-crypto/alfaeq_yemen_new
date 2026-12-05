#!/usr/bin/env python3
"""Apply SQL migrations through the Supabase Management API.

The previous workflow needed the Postgres password and the stored one was
rejected, so every migration run failed before applying anything. The
Management API token that the function deploys already use can run SQL, so
this path needs no database password at all.

Each file runs in one transaction together with its ledger row, so a failing
migration leaves neither partial schema nor a recorded success.

Usage:
    SUPABASE_ACCESS_TOKEN=sbp_... python3 tools/apply_migrations.py --all
    SUPABASE_ACCESS_TOKEN=sbp_... python3 tools/apply_migrations.py --files a.sql
    SUPABASE_ACCESS_TOKEN=sbp_... python3 tools/apply_migrations.py --all --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = os.environ.get("SUPABASE_API_BASE", "https://api.supabase.com") + "/v1/projects/{ref}/database/query"
DEFAULT_REF = "esvljorjykzgrpnrxnma"
MIGRATIONS = Path("supabase/migrations")

LEDGER_DDL = (
    "create table if not exists public.schema_migrations ("
    "filename text primary key, checksum text not null, "
    "applied_at timestamptz not null default now(), "
    "applied_by text not null default current_user);"
    "alter table public.schema_migrations enable row level security;"
    "revoke all on public.schema_migrations from anon, authenticated;"
)


class ApiError(RuntimeError):
    pass


def run_sql(token: str, ref: str, sql: str) -> list[dict]:
    req = urllib.request.Request(
        API.format(ref=ref),
        data=json.dumps({"query": sql}).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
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


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def applied_ledger(token: str, ref: str) -> dict[str, str]:
    rows = run_sql(token, ref, "select filename, checksum from public.schema_migrations")
    return {r["filename"]: r["checksum"] for r in rows}


def quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_apply_sql(path: Path, digest: str) -> str:
    return (
        "begin;\n"
        + path.read_text(encoding="utf-8")
        + "\n;\n"
        + "insert into public.schema_migrations (filename, checksum) values ("
        + quote(str(path))
        + ", "
        + quote(digest)
        + ") on conflict (filename) do update set checksum = excluded.checksum, "
        + "applied_at = now();\n"
        + "commit;"
    )


def ordered(paths: list[Path]) -> list[Path]:
    """Sort by version, but always apply baseline files first.

    The baseline carries tables that predate the ledger. Its own version is
    recent (it is generated from the live catalog), so a plain filename sort
    would run it after the migrations whose foreign keys depend on those
    tables. Baselines are therefore hoisted ahead of everything else.
    """
    return sorted(paths, key=lambda p: (0 if "baseline" in p.name else 1, p.name))


def select(paths: list[Path], ledger: dict[str, str]) -> list[Path]:
    chosen: list[Path] = []
    for path in paths:
        digest = checksum(path)
        recorded = ledger.get(str(path))
        if recorded is None:
            chosen.append(path)
        elif recorded != digest:
            print(
                f"::warning::{path} was applied before but has changed since "
                f"(recorded {recorded[:12]}, now {digest[:12]}). Skipping; write "
                "a new migration instead of editing an applied one.",
                file=sys.stderr,
            )
        else:
            print(f"Already applied: {path}")
    return chosen


def audit_ledger(token: str, ref: str) -> int:
    """Compare the two ledgers with the files on disk. Read-only."""
    files = sorted(MIGRATIONS.glob("*.sql"))
    by_version: dict[str, list[str]] = {}
    for path in files:
        by_version.setdefault(path.name.split("_")[0], []).append(path.name)
    duplicates = {v: names for v, names in by_version.items() if len(names) > 1}

    rows = run_sql(
        token,
        ref,
        "select filename from public.schema_migrations order by filename",
    )
    # The ledger stores the path used at apply time, e.g.
    # "supabase/migrations/2026..._x.sql", not the bare file name.
    recorded = {r["filename"] for r in rows}
    known_paths = {str(path) for path in files}

    cli_rows: list[dict] = []
    has_cli = run_sql(
        token,
        ref,
        "select exists (select 1 from information_schema.schemata "
        "where schema_name = 'supabase_migrations') as present",
    )
    if has_cli and has_cli[0].get("present"):
        cli_rows = run_sql(
            token,
            ref,
            "select version, name from supabase_migrations.schema_migrations "
            "order by version",
        )

    print(f"Files: {len(files)}  unique versions: {len(by_version)}")
    print(f"public.schema_migrations rows: {len(recorded)}")
    print(f"supabase_migrations.schema_migrations rows: {len(cli_rows)}")

    if duplicates:
        print("\n--- duplicate versions (the CLI requires them to be unique) ---")
        for version, names in sorted(duplicates.items()):
            print(f"  {version}")
            for name in names:
                print(f"    {name}")
    else:
        print("\n--- duplicate versions (the CLI requires them to be unique) --- none ---")

    missing = sorted(
        version
        for version, names in by_version.items()
        if not any(
            f"supabase/migrations/{name}" in recorded or name in recorded
            for name in names
        )
    )
    if missing:
        print("\n--- versions with no row in public.schema_migrations ---")
        for version in missing:
            print(f"  {version}  {', '.join(by_version[version])}")

    unknown = sorted(recorded - known_paths)
    if unknown:
        print("\n--- ledger rows with no local file ---")
        for name in unknown:
            print(f"  {name}")

    if cli_rows:
        remote = {str(r["version"]) for r in cli_rows}
        absent = sorted(remote - set(by_version))
        print("\n--- CLI versions with no local file (this breaks Supabase Preview) ---")
        if absent:
            names = {str(r["version"]): r.get("name") or "" for r in cli_rows}
            local_stems = {p.stem.split("_", 1)[1] for p in files}
            for version in absent:
                name = names.get(version, "")
                # A recorded name that matches a local file means the file was
                # renamed after it was applied; otherwise nothing was ever
                # committed for that version.
                mark = "renamed" if name in local_stems else "not in repo"
                print(f"  {version}  {name}  [{mark}]")
        else:
            print("  none")
        local_only = sorted(set(by_version) - remote)
        print(f"\n--- local versions the CLI has not recorded: {len(local_only)} ---")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="every migration in the repo")
    group.add_argument("--files", nargs="+", help="explicit migration paths")
    group.add_argument(
        "--audit-ledger",
        action="store_true",
        help="read-only: compare both ledgers with the files on disk",
    )
    parser.add_argument("--dry-run", action="store_true", help="select only")
    parser.add_argument(
        "--continue-on-error", action="store_true", help="keep going after a failure"
    )
    args = parser.parse_args()

    token = os.environ.get("SUPABASE_ACCESS_TOKEN", "").strip()
    ref = os.environ.get("SUPABASE_PROJECT_REF", "").strip() or DEFAULT_REF
    if not token:
        print("::error::SUPABASE_ACCESS_TOKEN is empty.", file=sys.stderr)
        return 1
    if not token.startswith("sbp_"):
        print(
            "::error::SUPABASE_ACCESS_TOKEN must start with sbp_ (a Supabase "
            "personal access token).",
            file=sys.stderr,
        )
        return 1

    if args.audit_ledger:
        try:
            run_sql(token, ref, "select 1 as ok")
        except ApiError as exc:
            print(f"::error::{exc}", file=sys.stderr)
            return 1
        return audit_ledger(token, ref)

    if args.all:
        paths = ordered(list(MIGRATIONS.glob("*.sql")))
    else:
        paths = ordered([Path(p) for p in args.files])
        for path in paths:
            if not path.is_file():
                print(f"::error::Missing file: {path}", file=sys.stderr)
                return 1
            if MIGRATIONS not in path.parents:
                print(
                    f"::error::Refusing to apply outside {MIGRATIONS}: {path}",
                    file=sys.stderr,
                )
                return 1

    try:
        run_sql(token, ref, "select 1 as ok")
        print(f"Management API reachable for project {ref}.")
        run_sql(token, ref, LEDGER_DDL)
        chosen = select(paths, applied_ledger(token, ref))
    except ApiError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    if not chosen:
        print("No migrations to apply.")
        return 0
    print("--- selected ---")
    for path in chosen:
        print(path)

    if args.dry_run:
        print("Dry run: nothing was applied.")
        return 0

    failed: list[Path] = []
    for path in chosen:
        print(f"::group::Applying {path}")
        try:
            run_sql(token, ref, build_apply_sql(path, checksum(path)))
            print(f"Applied {path}")
        except ApiError as exc:
            print(f"::error::FAILED {path}: {exc}", file=sys.stderr)
            if not args.continue_on_error:
                print("::endgroup::")
                return 1
            print("::warning::continuing because --continue-on-error is set")
            failed.append(path)
        finally:
            print("::endgroup::")

    if failed:
        print("::warning::These migrations did not apply and are still unrecorded:")
        for path in failed:
            print(f"  {path}")
    print("Selected migrations processed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
