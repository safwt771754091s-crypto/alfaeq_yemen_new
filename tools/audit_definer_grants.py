"""Report SECURITY DEFINER functions that anon can still call.

Postgres grants EXECUTE on a new function to PUBLIC by default, so a DEFINER
function is callable by anon until a migration revokes it. CREATE OR REPLACE
keeps the existing ACL, so the effective grant is the last revoke/grant for that
name in migration order. This walks the history and reports the final state.

Usage: python3 tools/audit_definer_grants.py
Exits non-zero when a public-schema DEFINER function is reachable by anon.
"""
import glob
import re
import sys

FUNC_RE = re.compile(
    r"create\s+(?:or\s+replace\s+)?function\s+([a-z_]+\.[a-z_0-9]+)\s*\(",
    re.IGNORECASE,
)
# grant/revoke ... on function <name>( ... ) to|from <roles>
ACL_RE = re.compile(
    r"\b(grant|revoke)\b[^;]*?\bon\s+function\s+([a-z_]+\.[a-z_0-9]+)\s*\([^)]*\)\s*"
    r"(?:to|from)\s+([a-z_,\s]+);",
    re.IGNORECASE,
)

files = sorted(glob.glob("supabase/migrations/*.sql"))

# name -> acl_open_to_anon
state = {}
# schema -> acl_open_to_anon (set by REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA)
schema_state = {}

SCHEMA_ALL_RE = re.compile(
    r"\b(grant|revoke)\b[^;]*?\bon\s+all\s+functions\s+in\s+schema\s+([a-z_]+)[^;]*?"
    r"(?:to|from)\s+([a-z_,\s]+);",
    re.IGNORECASE,
)
DEFAULT_PRIV_RE = re.compile(
    r"alter\s+default\s+privileges[^;]*?in\s+schema\s+([a-z_]+)\s+"
    r"revoke\s+execute\s+on\s+functions\s+from\s+(public|anon)",
    re.IGNORECASE,
)

for path in files:
    sql = open(path, encoding="utf-8").read()

    # A schema-wide revoke applies to everything already created there.
    for m in SCHEMA_ALL_RE.finditer(sql):
        verb, schema, roles = m.group(1).lower(), m.group(2).lower(), m.group(3).lower()
        if "public" in roles or "anon" in roles:
            schema_state[schema] = verb == "grant"
            if verb == "revoke":
                for name in list(state):
                    if name.startswith(schema + "."):
                        state[name] = False

    default_locked = {m.group(1).lower() for m in DEFAULT_PRIV_RE.finditer(sql)}

    matches = list(FUNC_RE.finditer(sql))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(sql)
        head = sql[m.start():end]
        cut = head.lower().find("as $$")
        if cut != -1:
            head = head[:cut]
        if not re.search(r"security\s+definer", head, re.IGNORECASE):
            continue
        name = m.group(1).lower()
        if name in state:
            continue  # CREATE OR REPLACE keeps the existing ACL
        schema = name.split(".", 1)[0]
        # A new function inherits PUBLIC EXECUTE unless a schema-wide revoke or a
        # default-privilege lock is already in force.
        state[name] = not (schema_state.get(schema) is False or schema in default_locked)

    for m in ACL_RE.finditer(sql):
        verb, name, roles = m.group(1).lower(), m.group(2).lower(), m.group(3).lower()
        if name not in state:
            continue
        if "public" in roles or "anon" in roles:
            state[name] = verb == "grant"


exposed = sorted(n for n, open_ in state.items() if open_ and n.startswith("public."))
private_open = sorted(n for n, open_ in state.items() if open_ and n.startswith("private."))

print(f"security definer functions: {len(state)}")
print(f"reachable by anon in public schema: {len(exposed)}")
for n in exposed:
    print("  ", n)
print(f"reachable by anon in private schema (not exposed via PostgREST): {len(private_open)}")

sys.exit(1 if exposed else 0)

