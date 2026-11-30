"""Guard the delete-account path against a silent, partial deletion.

`delete-account` removes the auth row first. Everything the user owns hangs off
`public.users`, so if the profile row is not removed the account disappears from
auth while its profile, orders and wallet rows survive - and the endpoint still
answers "deleted". Migration 20261201020000 installs a trigger that covers this,
but a deletion must not depend on a migration being deployed, and the audit
insert into `account_deletions` must not fail silently either.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SRC = Path("supabase/functions/delete-account/index.ts")


def main() -> int:
    if not SRC.exists():
        print(f"FAIL {SRC} not found")
        return 1

    src = SRC.read_text()
    problems = []

    if not re.search(r'from\("users"\)\s*\.delete\(\)', src):
        problems.append(
            "no explicit profile delete: removal depends on the auth.users trigger alone"
        )
    if "profile_removed" not in src:
        problems.append("does not report whether the profile row was removed")
    if "auditError" not in src:
        problems.append("ignores the account_deletions insert, so a missing table deletes silently")

    for problem in problems:
        print(f"::error::delete-account {problem}")

    if problems:
        print(f"FAIL delete-account can report success without removing the profile ({len(problems)} problems)")
        return 1

    print("PASS delete-account removes the profile and reports it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
