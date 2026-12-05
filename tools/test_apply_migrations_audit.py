#!/usr/bin/env python3
"""Checks for the --audit-ledger mode of tools/apply_migrations.py.

Runs the real tool against a stub Management API, so the code path exercised
is the one CI runs. No network and no database needed:

    python3 tools/test_apply_migrations_audit.py
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import http.server

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "apply_migrations.py"
MIGRATIONS = ROOT / "supabase" / "migrations"

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    if ok:
        print(f"PASS  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        failures.append(name)


class Stub(http.server.BaseHTTPRequestHandler):
    ledger: list[dict] = []
    cli: list[dict] = []
    schema_present = True

    def do_POST(self) -> None:
        query = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["query"]
        if "from public.schema_migrations order by filename" in query:
            out = self.ledger
        elif "from supabase_migrations.schema_migrations" in query:
            out = self.cli
        elif "information_schema.schemata" in query:
            out = [{"present": self.schema_present}]
        else:
            out = [{"ok": 1}]
        body = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


def run_audit() -> tuple[int, str]:
    server = http.server.HTTPServer(("127.0.0.1", 0), Stub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {
            **os.environ,
            "SUPABASE_API_BASE": f"http://127.0.0.1:{server.server_port}",
            "SUPABASE_ACCESS_TOKEN": "sbp_test",
            "SUPABASE_PROJECT_REF": "testref",
        }
        proc = subprocess.run(
            [sys.executable, str(TOOL), "--audit-ledger"],
            capture_output=True,
            text=True,
            env=env,
            cwd=ROOT,
        )
        return proc.returncode, proc.stdout + proc.stderr
    finally:
        server.shutdown()
        server.server_close()


def main() -> int:
    files = sorted(MIGRATIONS.glob("*.sql"))
    versions: dict[str, list[str]] = {}
    for path in files:
        versions.setdefault(path.name.split("_")[0], []).append(path.name)

    # Everything recorded, remote matches local: nothing to report.
    Stub.ledger = [{"filename": str(p.relative_to(ROOT))} for p in files]
    Stub.cli = [{"version": v, "name": "x"} for v in versions]
    code, out = run_audit()
    check("clean ledger exits 0", code == 0, out[-300:])
    check(
        "clean ledger reports no missing remote file",
        "--- CLI versions with no local file" in out and "none" in out,
        out[-300:],
    )
    duplicate_line = next(
        (line for line in out.splitlines() if "duplicate versions" in line), ""
    )
    check(
        "clean ledger reports no duplicate versions",
        "none" in duplicate_line,
        duplicate_line or out[-300:],
    )

    # A remote version with no local file is exactly what breaks Preview.
    Stub.cli = Stub.cli + [{"version": "20260101000000", "name": "ghost"}]
    code, out = run_audit()
    check("ghost remote version is reported", "20260101000000" in out, out[-300:])
    check("ghost run still exits 0", code == 0, out[-300:])
    check("unknown ghost name is marked not in repo", "[not in repo]" in out, out[-300:])

    # A ghost whose name matches a local file was renamed after it was applied.
    Stub.cli = Stub.cli[:-1] + [
        {"version": "20260101000000", "name": files[0].stem.split("_", 1)[1]}
    ]
    code, out = run_audit()
    check("matching ghost name is marked renamed", "[renamed]" in out, out[-300:])

    # A missing CLI schema must not crash the audit.
    Stub.schema_present = False
    Stub.cli = []
    code, out = run_audit()
    check("missing CLI schema does not crash", code == 0, out[-300:])
    check(
        "missing CLI schema is stated, not invented",
        "supabase_migrations.schema_migrations rows: 0" in out,
        out[-300:],
    )
    Stub.schema_present = True

    # A local file with no ledger row must be listed.
    Stub.ledger = []
    Stub.cli = [{"version": v, "name": "x"} for v in versions]
    code, out = run_audit()
    check("unrecorded local version is listed", "no row in public.schema_migrations" in out, out[-300:])

    # The ledger stores full paths. Comparing them against bare file names
    # reported every row as an orphan.
    Stub.ledger = [{"filename": f"supabase/migrations/{p.name}"} for p in files]
    Stub.cli = [{"version": v, "name": "x"} for v in versions]
    code, out = run_audit()
    check(
        "full-path ledger rows are not orphans",
        "--- ledger rows with no local file ---" not in out,
        out[-300:],
    )
    check(
        "full-path ledger rows count as recorded",
        "--- versions with no row in public.schema_migrations ---" not in out,
        out[-300:],
    )

    print()
    if failures:
        print(f"FAILED {len(failures)}: {failures}")
        return 1
    print("All audit checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
