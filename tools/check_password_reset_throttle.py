#!/usr/bin/env python3
"""Guard the password-recovery throttle contract.

The SQL function `claim_password_reset` is the only thing standing between an
anonymous caller and unlimited recovery mail. Its semantics are subtle (a
conditional ON CONFLICT plus a rolling window), so this runs it against a real
PostgreSQL instance rather than trusting a reading of the source.

Usage:
    python3 tools/check_password_reset_throttle.py

Exit code 0 means every assertion held. Any failure prints the offending case
and exits non-zero. Set PGURL to test against a different database; by default
it uses a throwaway cluster only if one is already reachable at PGURL.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

MIGRATION = Path("supabase/migrations/20261201030000_password_reset_throttle.sql")
DEFAULT_URL = "postgresql://postgres@/postgres?host=/tmp&port=55432"


def psql(url: str, sql: str, allow_error: bool = False) -> str:
    args = ["psql", url, "-tAc", sql]
    if not allow_error:
        args[2:2] = ["-v", "ON_ERROR_STOP=1"]
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0 and not allow_error:
        raise RuntimeError(result.stderr.strip() or "psql failed")
    return (result.stdout + result.stderr).strip()


def apply_schema(url: str) -> None:
    psql(url, "create schema if not exists private")
    for role in ("anon", "authenticated", "service_role"):
        psql(
            url,
            f"do $$ begin create role {role}; exception when duplicate_object then null; end $$",
        )
    psql(url, MIGRATION.read_text())


def main() -> int:
    url = os.environ.get("PGURL", DEFAULT_URL)
    if not MIGRATION.exists():
        print(f"FAIL missing migration: {MIGRATION}")
        return 1

    try:
        apply_schema(url)
    except RuntimeError as exc:
        print(f"FAIL could not prepare database: {exc}")
        return 1

    psql(url, "truncate private.password_reset_throttle")
    failures: list[str] = []

    def check(label: str, sql: str, expected: str) -> None:
        actual = psql(url, sql)
        if actual != expected:
            failures.append(f"{label}: expected {expected!r}, got {actual!r}")

    check("first send allowed", "select public.claim_password_reset('a@x.com')", "t")
    check("immediate repeat blocked", "select public.claim_password_reset('a@x.com')", "f")
    check(
        "case and whitespace share a key",
        "select public.claim_password_reset('  A@X.COM ')",
        "f",
    )
    check("other address unaffected", "select public.claim_password_reset('b@x.com')", "t")
    check("blank address refused", "select public.claim_password_reset('')", "f")
    check("null address refused", "select public.claim_password_reset(null)", "f")

    # Five per address per day, with a five-minute gap between sends.
    psql(url, "truncate private.password_reset_throttle")
    allowed = []
    for _ in range(6):
        psql(
            url,
            "update private.password_reset_throttle set last_sent_at = now() - interval '6 minutes' "
            "where email_key = 'cap@x.com'",
        )
        allowed.append(psql(url, "select public.claim_password_reset('cap@x.com')"))
    if allowed != ["t"] * 5 + ["f"]:
        failures.append(f"daily cap: expected 5 allowed then refused, got {allowed}")

    # The window rolls over, so the address is not blocked forever.
    psql(
        url,
        "update private.password_reset_throttle set window_start = now() - interval '25 hours', "
        "last_sent_at = now() - interval '6 minutes' where email_key = 'cap@x.com'",
    )
    check("allowed again after the window", "select public.claim_password_reset('cap@x.com')", "t")

    # Anon and authenticated must not be able to suppress someone else's reset.
    for role in ("anon", "authenticated"):
        out = psql(
            url,
            f"set role {role}; select public.claim_password_reset('victim@x.com')",
            allow_error=True,
        )
        if "permission denied" not in out:
            failures.append(f"{role} could execute claim_password_reset: {out!r}")

    if failures:
        for line in failures:
            print(f"FAIL {line}")
        return 1

    print("PASS password-recovery throttle holds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
