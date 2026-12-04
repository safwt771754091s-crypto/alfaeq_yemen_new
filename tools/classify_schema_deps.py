#!/usr/bin/env python3
"""Classify every object the migrations reference into one of three buckets.

  created-later  a migration does create it, but only after a migration that
                 uses it: an ordering defect, fixed by moving the definition up
  created-nowhere no migration ever creates it: it exists only in production
  platform       auth.* / storage.* / vault.* / cron.* / net.*: Supabase owns it

The point is to separate cascade failures from genuinely missing objects, so a
fix targets the cause instead of stubbing whatever the error mentions.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIG = ROOT / "supabase" / "migrations"

CREATE = re.compile(
    r"create\s+(?:or\s+replace\s+)?function\s+([a-z_][\w.]*)\s*\(", re.IGNORECASE)
TABLE = re.compile(
    r"create\s+table\s+(?:if\s+not\s+exists\s+)?([a-z_][\w.]*)", re.IGNORECASE)
CALL = re.compile(r"\b((?:public|private|auth|storage|vault|cron|net)\.[a-z_]\w*)\s*\(", re.IGNORECASE)
PLATFORM = ("auth.", "storage.", "vault.", "cron.", "net.", "extensions.", "realtime.")

# Objects Postgres/Supabase provide; not ours to create.
BUILTIN = {
    "public.gen_random_uuid", "public.uuid_generate_v4", "public.digest",
    "public.hmac", "public.crypt", "public.gen_salt", "public.pgp_sym_encrypt",
    "public.pgp_sym_decrypt", "public.jsonb_build_object", "public.jsonb_agg",
    "public.array_agg", "public.string_agg", "public.to_tsvector", "public.now",
    "public.coalesce", "public.greatest", "public.least", "public.row_to_json",
    "public.json_build_object", "public.json_agg",
}


def main() -> None:
    files = sorted(MIG.glob("*.sql"))
    created: dict[str, list[str]] = {}
    used: dict[str, list[str]] = {}

    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")
        for name in CREATE.findall(text) + TABLE.findall(text):
            created.setdefault(name.lower(), []).append(f.name)
        for name in CALL.findall(text):
            used.setdefault(name.lower(), []).append(f.name)

    rows = {"created-later": [], "created-nowhere": [], "platform": []}
    for name, users in sorted(used.items()):
        if name.startswith(PLATFORM) or name in BUILTIN:
            continue
        makers = created.get(name)
        first_use = users[0]
        if makers:
            if makers[0] > first_use:
                rows["created-later"].append((name, first_use, makers[0], len(users)))
        else:
            rows["created-nowhere"].append((name, first_use, "", len(users)))

    for bucket, items in rows.items():
        print(f"\n=== {bucket} ({len(items)}) ===")
        for name, first_use, maker, n in items:
            extra = f"  created in {maker}" if maker else ""
            print(f"  {name:55} first used {first_use}  ({n} uses){extra}")


if __name__ == "__main__":
    main()
