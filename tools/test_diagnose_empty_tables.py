#!/usr/bin/env python3
"""Tests for tools/diagnose_empty_tables.py.

The tool runs with a token that can write to production, so the most important
property is not the report: it is that a non-SELECT statement cannot reach the
server. Most of these checks attack that.
"""

from __future__ import annotations

import http.server
import json
import os
import threading

import diagnose_empty_tables as diag


class Stub:
    """Records every query the tool sends, and answers like the Management API."""

    queries: list[str] = []


def handler(payloads):
    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            query = body.get("query", "")
            Stub.queries.append(query)
            for needle, rows in payloads:
                if needle in query:
                    data = json.dumps(rows).encode()
                    break
            else:
                data = b"[]"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    return H


COUNT_ROWS = [
    {"name": "public.payment_providers", "n": 0},
    {"name": "public.wallet_deposits", "n": 0},
    {"name": "public.master_bank_accounts", "n": 0},
    {"name": "public.device_tokens", "n": 0},
    {"name": "private.push_dispatch_config", "n": 0},
    {"name": "public.orders", "n": 4},
    {"name": "public.stores", "n": 1},
    {"name": "public.products", "n": 3906},
    {"name": "public.users", "n": 3},
]

RLS_ROWS = [
    {"name": "public.payment_providers", "rls": True, "policies": 3, "acl": None},
    {"name": "public.wallet_deposits", "rls": True, "policies": 2, "acl": None},
    {"name": "public.device_tokens", "rls": True, "policies": 0, "acl": None},
    {"name": "public.orders", "rls": True, "policies": 4, "acl": None},
]

GRANT_ROWS = [
    {"name": "public.wallet_deposits", "grantee": "authenticated", "privilege_type": "INSERT"},
    {"name": "public.orders", "grantee": "authenticated", "privilege_type": "INSERT"},
]

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n      {detail}"))
    if not ok:
        failures.append(name)


def run_with(payloads):
    server = http.server.HTTPServer(("127.0.0.1", 0), handler(payloads))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    os.environ["SUPABASE_API_BASE"] = f"http://127.0.0.1:{server.server_port}"
    os.environ["SUPABASE_ACCESS_TOKEN"] = "test-token"
    Stub.queries = []
    try:
        code = diag.main(["--ref", "testref"])
    finally:
        server.shutdown()
        os.environ.pop("SUPABASE_API_BASE", None)
    return code, Stub.queries


# 1) The guard itself, with no server involved.
for bad in [
    "insert into public.orders values (1)",
    "update public.orders set status = 'x'",
    "delete from public.orders",
    "drop table public.orders",
    "alter table public.orders add column x int",
    "select 1; insert into public.orders values (1)",
]:
    try:
        diag.assert_read_only(bad)
        check(f"refuses {bad.split()[0]}", False, "guard let it through")
    except ValueError:
        check(f"refuses {bad.split()[0]}", True)

for good in ["select 1", "  SELECT count(*) from public.orders", "select\n1"]:
    try:
        diag.assert_read_only(good)
        check(f"allows {good.strip()[:20]}", True)
    except ValueError as exc:
        check(f"allows {good.strip()[:20]}", False, str(exc))

# 2) End to end: the report is produced and every query sent was a SELECT.
code, queries = run_with([("union all", COUNT_ROWS), ("pg_policy", RLS_ROWS), ("role_table_grants", GRANT_ROWS)])
check("exits zero on a healthy run", code == 0, f"exit {code}")
check("sent at least three queries", len(queries) >= 3, str(len(queries)))
check(
    "every query was a SELECT",
    all(q.strip().lower().startswith("select") for q in queries),
    [q[:40] for q in queries if not q.strip().lower().startswith("select")],
)
check(
    "no query mentions a write verb",
    not any(v in q.lower() for q in queries for v in ("insert into", "delete from", "update public", "drop ")),
    "a write verb reached the server",
)

# 3) The verdicts must name the real cause, not just report a zero.
verdicts = {
    "payment_providers": diag.verdict("public.payment_providers", 0, RLS_ROWS[0], [], {}),
    "wallet_deposits": diag.verdict("public.wallet_deposits", 0, RLS_ROWS[1], ["authenticated"], {}),
    "device_tokens": diag.verdict("public.device_tokens", 0, RLS_ROWS[2], [], {"public.users": 0}),
    "orders": diag.verdict("public.orders", 4, RLS_ROWS[3], ["authenticated"], {}),
}
check("payment_providers reports no INSERT grant", "no role holds INSERT" in verdicts["payment_providers"], verdicts["payment_providers"])
check("device_tokens reports a blocked prerequisite", "prerequisite" in verdicts["device_tokens"], verdicts["device_tokens"])
check("a populated table reports ok", verdicts["orders"].startswith("ok"), verdicts["orders"])

# 4) A prerequisite that IS populated must not be blamed.
ok_verdict = diag.verdict("public.device_tokens", 0, RLS_ROWS[2], ["authenticated"], {"public.users": 3})
check(
    "does not blame a populated prerequisite",
    "prerequisite" not in ok_verdict,
    ok_verdict,
)

# 4b) A table that does not exist must be named, not silently counted as zero.
missing = diag.verdict("public.profiles", -1, None, [], {})
check("absent table is reported as missing", missing.startswith("missing"), missing)
check("absent table is not blamed on grants", "INSERT" not in missing, missing)

# 5) Missing token fails loudly instead of printing an empty report.
os.environ.pop("SUPABASE_ACCESS_TOKEN", None)
check("fails without a token", diag.main(["--ref", "x"]) == 2)

print()
if failures:
    print(f"FAILED {len(failures)}: {failures}")
    raise SystemExit(1)
print("All diagnostics checks passed.")
