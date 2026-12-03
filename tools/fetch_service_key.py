#!/usr/bin/env python3
"""Print the project's service-role key, fetched with the Management API token.

The repository secret SUPABASE_SERVICE_ROLE_KEY holds the project ref instead of
a key, so every image sweep stopped at the guard. The token that already works
(SUPABASE_ACCESS_TOKEN) can read the key list, so the workflows can take the key
from there and the broken secret stops mattering.

The key is written to stdout and never logged: the workflows capture it into
GITHUB_ENV with `>> "$GITHUB_ENV"`, which masks it in the run log.

Preference order is deliberate. The legacy `service_role` JWT is used when
present because the newer `sb_secret_` key is rejected by this project's
Storage API with `Invalid Compact JWS`; both are tried only if the JWT is gone.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request

DEFAULT_REF = "esvljorjykzgrpnrxnma"


def jwt_role(token: str) -> str:
    """Return the role a Supabase key acts as, or '' when it is not a key."""
    token = (token or "").strip()
    if token.startswith("sb_secret_"):
        return "service_role"
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload)).get("role", "")
    except Exception:
        return ""


def main() -> int:
    token = os.environ.get("SUPABASE_ACCESS_TOKEN", "").strip()
    ref = os.environ.get("SUPABASE_PROJECT_REF", "").strip() or DEFAULT_REF

    # --role lets the workflow judge a stored secret without a second script:
    # the prefix test alone passed a valid anon key, which reads but cannot write.
    role_arg = os.environ.get("KEY_TO_INSPECT")
    if role_arg is not None:
        print(jwt_role(role_arg))
        return 0

    if not token.startswith("sbp_"):
        print(
            "::error::SUPABASE_ACCESS_TOKEN is missing or is not a Supabase "
            "personal access token (sbp_...).",
            file=sys.stderr,
        )
        return 1

    req = urllib.request.Request(
        f"https://api.supabase.com/v1/projects/{ref}/api-keys",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            keys = json.load(resp)
    except urllib.error.HTTPError as exc:
        print(f"::error::Could not list API keys: HTTP {exc.code}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as exc:
        print(f"::error::Could not list API keys: {exc}", file=sys.stderr)
        return 1

    by_name = {k.get("name"): k.get("api_key", "") for k in keys}
    for name in ("service_role", "default", "secret"):
        value = by_name.get(name, "")
        if value and value.startswith(("eyJ", "sb_secret_")):
            print(value)
            return 0

    print(
        "::error::The project has no service_role or secret key to use.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
