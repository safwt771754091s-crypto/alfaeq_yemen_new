#!/usr/bin/env python3
"""Replay supabase/migrations against a real Supabase Postgres image.

Unlike a plain postgres container, supabase/postgres ships auth, storage,
vault, pg_cron, pg_net and pgroonga, so a failure here is a defect in the
migration chain rather than a missing platform feature.

Each migration runs in its own transaction, exactly once, on a fresh database.
--stubs applies supabase/baseline/00_production_objects.sql first; omit it to
see which objects the migrations assume exist.

Usage:
    python3 tools/replay_migrations.py --stubs
    python3 tools/replay_migrations.py --keep --container pgsupa
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "supabase" / "migrations"
BASELINE = MIGRATIONS / "20261204000000_baseline_core_schema_v1.sql"
OBJECTS = ROOT / "supabase" / "baseline" / "00_production_objects.sql"
PLATFORM = ROOT / "supabase" / "baseline" / "01_platform_functions.sql"
IMAGE = "supabase/postgres:15.8.1.060"
DB = "postgres"

# Applied by hand while the baseline is being repaired; excluded so the count
# reflects the chain itself.
SKIP = {"20261203190500_priority_automation_inbox_claim_v1.sql"}


def sh(*args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, input=stdin, capture_output=True)


def psql(container: str, sql: bytes | str, stop: bool = True) -> subprocess.CompletedProcess:
    data = sql.encode() if isinstance(sql, str) else sql
    return subprocess.run(
        ["docker", "exec", "-i", container, "psql", "-U", "postgres", "-d", DB,
         "-q", "-v", "ON_ERROR_STOP=1" if stop else "OFF"],
        input=data, capture_output=True,
    )


def start(container: str) -> None:
    sh("docker", "rm", "-f", container)
    sh("docker", "run", "-d", "--name", container,
       "-e", "POSTGRES_PASSWORD=test", "-e", f"POSTGRES_DB={DB}", IMAGE)
    if not wait_ready(container):
        sys.exit("postgres did not become ready")
    # The image initialises extensions on first boot and then restarts the
    # server. pg_isready answers during that first phase, so a connection made
    # too early dies mid-migration. Wait for the second, settled boot.
    time.sleep(5)
    if not wait_ready(container):
        sys.exit("postgres did not come back after initialisation")


def wait_ready(container: str) -> bool:
    for _ in range(90):
        if sh("docker", "exec", container, "pg_isready", "-U", "postgres").returncode == 0:
            return True
        time.sleep(2)
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--container", default="pgsupa")
    ap.add_argument("--keep", action="store_true", help="reuse a running container")
    ap.add_argument("--stubs", action="store_true", help="apply production-only objects first")
    ap.add_argument("--chronological", action="store_true",
                    help="apply every migration in filename order, the baseline included, "
                         "instead of forcing the baseline to run first")
    args = ap.parse_args()

    if not args.keep:
        start(args.container)

    if args.stubs:
        r = psql(args.container, OBJECTS.read_bytes())
        if r.returncode != 0:
            print("production objects failed:", r.stderr.decode()[:400])
            return 1
        print(f"applied {OBJECTS.name}")

    r = psql(args.container, PLATFORM.read_bytes())
    if r.returncode != 0:
        print("platform functions failed:", r.stderr.decode()[:400])
        return 1

    if not args.chronological:
        r = psql(args.container, BASELINE.read_bytes())
        if r.returncode != 0:
            print("baseline failed:", r.stderr.decode()[:600])
            return 1
        print(f"applied {BASELINE.name}")

    files = sorted(MIGRATIONS.glob("*.sql"))
    if args.chronological:
        # The baseline carries the newest timestamp, so this puts it last. That
        # is the only ordering a real rebuild would ever use.
        files = [f for f in files if f.name not in SKIP]
    else:
        files = [f for f in files if f.name != BASELINE.name and f.name not in SKIP]
    ok, failures = 0, []
    for f in files:
        r = psql(args.container, f.read_bytes())
        if r.returncode == 0:
            ok += 1
        else:
            err = next((l for l in r.stderr.decode().splitlines() if "ERROR" in l), "?")
            failures.append((f.name, err.strip()))

    total = ok + len(failures)
    print(f"\napplied={ok} failed={len(failures)} total={total}")
    for name, err in failures:
        print(f"  {name}\n      {err}")
    return 0 if not failures else 2


if __name__ == "__main__":
    raise SystemExit(main())
