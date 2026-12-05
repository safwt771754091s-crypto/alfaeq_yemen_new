#!/usr/bin/env python3
"""Checks for tools/repair_cli_ledger.py.

Runs the real script against a stub Management API that records the SQL it is
sent, so the assertions cover the statements CI would really execute. No
network and no database needed:

    python3 tools/test_repair_cli_ledger.py
"""

from __future__ import annotations

import http.server
import json
import os
import pathlib
import subprocess
import sys
import threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "repair_cli_ledger.py"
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
    ours: list[dict] = []
    present = True
    writes: list[str] = []

    def do_POST(self) -> None:
        query = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["query"]
        lowered = query.lower()
        if "to_regclass" in lowered:
            out = [{"ok": self.present}]
        elif "insert into" in lowered or "delete from" in lowered or lowered.startswith("begin"):
            type(self).writes.append(query)
            out = []
        elif "from supabase_migrations.schema_migrations" in lowered:
            out = self.ledger
        elif "from public.schema_migrations" in lowered:
            out = self.ours
        else:
            out = []
        body = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


def run(*args: str) -> tuple[int, str]:
    server = http.server.HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        env = {
            **os.environ,
            "SUPABASE_API_BASE": f"http://127.0.0.1:{server.server_port}",
            "SUPABASE_ACCESS_TOKEN": "sbp_test",
        }
        proc = subprocess.run(
            [sys.executable, str(TOOL), "--ref", "testref", *args],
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
    everything = [{"filename": f"supabase/migrations/{p.name}"} for p in files]

    # A ledger that already matches must be left alone.
    Stub.ledger = [{"version": v, "name": "x"} for v in versions]
    Stub.ours = everything
    Stub.writes = []
    code, out = run()
    check("matching ledger exits 0", code == 0, out[-300:])
    check("matching ledger writes nothing", Stub.writes == [], Stub.writes)

    # An empty ledger: every local version is inserted, nothing is deleted.
    Stub.ledger = []
    Stub.ours = everything
    Stub.writes = []
    code, out = run()
    check("dry run exits 0", code == 0, out[-300:])
    check("dry run writes nothing", Stub.writes == [], Stub.writes)
    check("dry run counts every local version", f"Local versions: {len(versions)}" in out, out[:400])

    # The evidence rule: a local version our ledger never recorded is not inserted.
    Stub.ledger = []
    Stub.ours = everything[:-1]
    Stub.writes = []
    code, out = run()
    missing_version = files[-1].name.split("_")[0]
    check("unverified version is reported", missing_version in out, out[-500:])
    check("unverified version is explained", "no row in public.schema_migrations" in out, out[-500:])
    code, out = run("--apply")
    sent = "\n".join(Stub.writes)
    check(
        "unverified version stays out of the insert",
        f"'{missing_version}'" not in sent,
        sent[:400],
    )

    # A renamed file: our ledger still holds the old path, so it must be updated,
    # otherwise our own tooling would run the migration again.
    Stub.ledger = []
    Stub.ours = everything[:-1] + [
        {"filename": "supabase/migrations/20200101000000_" + files[-1].name.split("_", 1)[1]}
    ]
    Stub.writes = []
    code, out = run("--apply")
    sent = "\n".join(Stub.writes)
    check("renamed file is reported in our ledger", "rows to renumber" in out, out[-500:])
    check(
        "renamed file updates our ledger path",
        f"update public.schema_migrations set filename = 'supabase/migrations/{files[-1].name}'" in sent,
        sent[:600],
    )
    check(
        "renamed file is still inserted into the CLI ledger",
        f"'{files[-1].name.split('_')[0]}'" in sent,
        sent[:600],
    )

    # A ghost is planned for deletion, never silently kept.
    Stub.ledger = [{"version": "20200101000000", "name": "ghost"}]
    Stub.ours = everything
    Stub.writes = []
    code, out = run()
    check("ghost is reported", "20200101000000" in out, out[-400:])
    check("ghost is marked not in repo", "[not in repo]" in out, out[-400:])

    # A rename is named in the plan so the owner can see what happened to it.
    renamed = files[0].name[len(files[0].name.split("_")[0]) + 1 : -4]
    Stub.ledger = [{"version": "20200101000000", "name": renamed}]
    Stub.ours = everything
    Stub.writes = []
    code, out = run()
    check("rename is shown with its local version", "[renamed" in out, out[-400:])
    check(
        "rename prints the version, not its characters",
        f"[renamed, local version {files[0].name.split('_')[0]}]" in out,
        out[-400:],
    )

    # A ledger version newer than every local file means the checkout is behind.
    Stub.ledger = [{"version": "99990101000000", "name": "future"}]
    Stub.ours = everything
    Stub.writes = []
    code, out = run("--apply")
    check("future ledger blocks the apply", code != 0, out[-400:])
    check("blocked future apply writes nothing", Stub.writes == [], Stub.writes)

    # The real apply: one transaction, inserts the missing, deletes the ghosts.
    Stub.ledger = [{"version": "20200101000000", "name": "ghost"}]
    Stub.ours = everything
    Stub.writes = []
    code, out = run("--apply")
    sent = "\n".join(Stub.writes)
    check("apply inserts the missing versions", "insert into" in sent, sent[:400])
    check("apply deletes the ghost", "'20200101000000'" in sent, sent[:400])
    check(
        "apply runs in one transaction",
        sent.count("begin") == 1 and sent.count("commit") == 1,
        sent[:400],
    )
    check("apply creates the ledger table if absent", "create table if not exists" in sent, sent[:400])
    check(
        "apply keeps the CLI's column shape",
        "statements text[]" in sent and "name text" in sent,
        sent[:400],
    )

    # The stub still reports the ghost after the write, so verify must fail.
    code, out = run("--apply")
    check("apply verifies the result", code != 0, out[-400:])

    print()
    if failures:
        print(f"FAILED {len(failures)}: {failures}")
        return 1
    print("All repair checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
