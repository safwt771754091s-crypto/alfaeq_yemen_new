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

API = "https://api.supabase.com/v1/projects/{ref}/database/query"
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true", help="every migration in the repo")
    group.add_argument("--files", nargs="+", help="explicit migration paths")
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

    if args.all:
        paths = sorted(MIGRATIONS.glob("*.sql"))
    else:
        paths = [Path(p) for p in args.files]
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
