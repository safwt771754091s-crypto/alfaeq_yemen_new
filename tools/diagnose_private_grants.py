#!/usr/bin/env python3
"""Report whether client-callable RPCs can actually run in a live database.

A wrapper in `public` that delegates to a `private` function is listed by
PostgREST and reported as executable by `has_function_privilege`, yet the call
fails at run time when the private target is not granted. PostgreSQL resolves
inner references lazily, so nothing complains until a customer tries.

This asks the catalog what is broken and how many roles can reach each entry
point. Read-only: every statement is a SELECT and the guard enforces it.

Usage:
    SUPABASE_ACCESS_TOKEN=sbp_... python3 tools/diagnose_private_grants.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

API_PATH = "/v1/projects/{ref}/database/query"
DEFAULT_REF = "esvljorjykzgrpnrxnma"
CLIENT_ROLES = ("anon", "authenticated")


def api_url(ref: str) -> str:
    # Read the base at call time. A module-level constant would freeze the
    # default and ignore SUPABASE_API_BASE set after import.
    base = os.environ.get("SUPABASE_API_BASE", "https://api.supabase.com").rstrip("/")
    return base + API_PATH.format(ref=ref)


class ApiError(RuntimeError):
    pass


def assert_read_only(sql: str) -> None:
    """Reject anything that is not a single plain SELECT.

    A read-only tool is only trustworthy if it enforces that itself; the token
    it runs with can write. Matching on substrings rejects innocent columns
    such as `created_at`, so statements are split and the leading keyword of
    each is checked instead.
    """
    statements = [s.strip() for s in sql.split(";") if s.strip()]
    if not statements:
        raise ValueError("empty statement")
    for statement in statements:
        # CTEs are deliberately rejected. A WITH query can contain data-
        # modifying statements (INSERT/UPDATE/DELETE/MERGE ... RETURNING),
        # so checking only its first keyword is not a read-only guarantee.
        # This diagnostic uses plain SELECT statements only.
        keyword = statement.split(None, 1)[0].lower()
        if keyword != "select":
            raise ValueError(f"refusing non-SELECT statement: {statement[:60]!r}")


def run_sql(token: str, ref: str, sql: str) -> list[dict]:
    assert_read_only(sql)
    req = urllib.request.Request(
        api_url(ref),
        data=json.dumps({"query": sql}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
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


# A wrapper is blocked when its body mentions a private function the role
# cannot execute. Matching on `private.<name>` keeps the test tied to real
# references instead of every function that merely exists.
#
# One row per (wrapper, referenced private function). `reachable_overloads`
# counts the arities of the target a client role may execute; the wrapper only
# breaks when that count is zero, because any one granted arity satisfies the
# call. Matching by name alone accuses a function that already works.
BLOCKED_SQL = """
select distinct
  pu.proname as wrapper,
  pg_get_function_identity_arguments(pu.oid) as args,
  pd.proname as blocked_target,
  pd.prosecdef as target_security_definer,
  pu.prosecdef as security_definer,
  (
    select count(*)
      from pg_proc o
      join pg_namespace onc on onc.oid = o.pronamespace
     where onc.nspname = 'private'
       and o.proname = pd.proname
       and (has_function_privilege('anon', o.oid, 'execute')
            or has_function_privilege('authenticated', o.oid, 'execute'))
  ) as reachable_overloads
from pg_proc pu
join pg_namespace nu on nu.oid = pu.pronamespace
join pg_proc pd on pd.prosrc is not null
join pg_namespace nd on nd.oid = pd.pronamespace
where nu.nspname = 'public'
  and nd.nspname = 'private'
  and pu.prosrc like '%private.' || pd.proname || '%'
  and (has_function_privilege('anon', pu.oid, 'execute')
       or has_function_privilege('authenticated', pu.oid, 'execute'))
order by 1, 2
"""

# The functions the storefront cannot work without. Absence from BLOCKED_SQL
# is only good news if the function is actually there.
CRITICAL = (
    "create_order",
    "create_order_paid",
    "create_pending_order",
    "transition_order",
    "ensure_my_wallet",
    "settle_order",
    "pay_mini_program",
    "assign_order_driver",
)

EXISTS_SQL = """
select p.proname,
       has_function_privilege('authenticated', p.oid, 'execute') as authenticated_can_execute,
       p.prosecdef as security_definer
from pg_proc p
join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'public'
  and p.proname = any(%s)
order by 1
"""

# `REVOKE EXECUTE ... FROM PUBLIC` also strips the access every role inherited
# from PUBLIC, so service_role can lose the server path at the same moment. Edge
# functions and triggers run as service_role, so this is a second outage, not a
# detail of the first, and it needs its own line in the report.
SERVER_SQL = """
select p.proname,
       pg_get_function_identity_arguments(p.oid) as args
from pg_proc p
join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'private'
  and p.prokind = 'f'
  and not has_function_privilege('service_role', p.oid, 'execute')
order by 1, 2
"""


# Money-minting paths. A migration closed these deliberately; the report has to
# keep saying so, because a later blanket grant would silently reopen them.
SENSITIVE = ("wallet_credit", "wallet_debit")

SENSITIVE_SQL = """
select p.proname,
       pg_get_function_identity_arguments(p.oid) as args,
       has_function_privilege('anon', p.oid, 'execute') as anon_can_execute,
       has_function_privilege('authenticated', p.oid, 'execute') as authenticated_can_execute,
       coalesce(array_to_string(p.proacl, ' | '), '(default: PUBLIC)') as acl
from pg_proc p
join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'public'
  and p.proname = any(%s)
order by 1, 2
"""


def literal_list(names: tuple[str, ...]) -> str:
    return "array[" + ",".join("'" + n.replace("'", "''") + "'" for n in names) + "]::text[]"


def classify(blocked: list[dict]) -> tuple[dict, dict, dict]:
    """Split rows into broken wrappers, definer-masked ones, and covered ones.

    A row is not a failure on its own: the same wrapper appears once per
    private function it references, and one granted overload anywhere in the
    chain is enough for the call to succeed. Returns three mappings of
    (name, args) -> targets.
    """
    broken: dict[tuple[str, str], list[str]] = {}
    masked: dict[tuple[str, str], list[str]] = {}
    covered: dict[tuple[str, str], list[str]] = {}
    for row in blocked:
        key = (row["wrapper"], row.get("args") or "")
        target = row["blocked_target"]
        if int(row.get("reachable_overloads") or 0) > 0:
            covered.setdefault(key, []).append(target)
        elif row.get("security_definer"):
            masked.setdefault(key, []).append(target)
        else:
            broken.setdefault(key, []).append(target)
    return broken, masked, covered


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default=os.environ.get("SUPABASE_PROJECT_REF", DEFAULT_REF))
    parser.add_argument("--json", action="store_true", help="print the raw rows as JSON")
    args = parser.parse_args()

    token = os.environ.get("SUPABASE_ACCESS_TOKEN", "")
    if not token:
        print("::error::SUPABASE_ACCESS_TOKEN is not set", file=sys.stderr)
        return 1

    try:
        blocked = run_sql(token, args.ref, BLOCKED_SQL)
        critical = run_sql(token, args.ref, EXISTS_SQL.replace("%s", literal_list(CRITICAL)))
        server_blocked = run_sql(token, args.ref, SERVER_SQL)
        sensitive = run_sql(token, args.ref, SENSITIVE_SQL.replace("%s", literal_list(SENSITIVE)))
    except ApiError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(
            {"blocked": blocked, "critical": critical, "server_blocked": server_blocked,
             "sensitive": sensitive},
            indent=2,
        ))
        return 0

    broken, masked, covered = classify(blocked)

    # A wrapper over a SECURITY DEFINER target is safe to grant: the target runs
    # as its owner and checks identity itself, so EXECUTE adds no reach. A
    # wrapper over an INVOKER target is not safe, because the caller would then
    # run the body with their own privileges.
    invoker_targets = sorted({
        row["blocked_target"]
        for row in blocked
        if not row.get("target_security_definer")
    })

    print(f"client-callable RPCs that fail on a private grant: {len(broken)}")
    for (name, args_), targets in sorted(broken.items()):
        print(f"  {name}({args_}) -> {', '.join('private.' + t for t in targets)}")

    if masked:
        print()
        print(f"not affected, SECURITY DEFINER: {len(masked)}")
        for (name, _args), targets in sorted(masked.items()):
            print(f"  {name} -> {', '.join('private.' + t for t in targets)}")

    if covered:
        print()
        print(f"not affected, a granted overload exists: {len(covered)}")
        for (name, _args), targets in sorted(covered.items()):
            print(f"  {name} -> {', '.join('private.' + t for t in targets)}")

    # Anything listed here cannot be fixed by granting EXECUTE: the wrapper would
    # run the private body with the caller's own privileges.
    print()
    if invoker_targets:
        print(f"targets that are NOT security definer (do not grant): {len(invoker_targets)}")
        for name in invoker_targets:
            print(f"  private.{name}")
    else:
        print("targets that are NOT security definer (do not grant): 0")

    print()
    open_wrappers = []
    if sensitive:
        print("money-minting wrappers:")
        for row in sensitive:
            leak = row["anon_can_execute"] or row["authenticated_can_execute"]
            state = "OPEN" if leak else "closed"
            print(f"  {row['proname']}({row['args']}): {state}  acl={row['acl']}")
            if leak:
                open_wrappers.append(row["proname"])
    else:
        print("money-minting wrappers: MISSING")

    print()
    print("critical paths:")
    present = {row["proname"]: row for row in critical}
    for name in CRITICAL:
        row = present.get(name)
        if row is None:
            print(f"  {name}: MISSING")
            continue
        verdict = "BROKEN" if any(n == name for n, _ in broken) else "ok"
        print(f"  {name}: {verdict} (authenticated execute={row['authenticated_can_execute']})")

    # A client outage and a server outage are different failures. service_role
    # losing EXECUTE breaks edge functions and triggers even when no customer is
    # involved, so it is reported on its own line.
    print()
    if server_blocked:
        print(f"private functions service_role cannot execute: {len(server_blocked)}")
        for row in server_blocked:
            print(f"  {row['proname']}({row['args']})")
    else:
        print("private functions service_role cannot execute: 0")

    # A broken customer path is a bug; an open money path is a security hole.
    # Failing the job makes the difference visible in CI instead of in a log
    # nobody reads.
    if open_wrappers:
        print(
            f"::error::money path open to clients: {', '.join(open_wrappers)}",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
