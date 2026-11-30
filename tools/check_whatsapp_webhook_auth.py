"""Prove whatsapp-webhook only accepts authenticated messages.

The webhook loads its config from Supabase Vault, so the auth decision is
exercised in isolation: `authorize` plus the two helpers it uses are lifted from
the function source and run under Deno against every config/signature
combination that matters.

Before the fix, an unset `appSecret` accepted any request regardless of
signature *or* fallback secret, which made both credentials decorative.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path("supabase/functions/whatsapp-webhook/index.ts")

CASES = """
const cases: Array<[string, any, any, string, boolean]> = [
  ["verifyToken only, no signature", { appSecret: null, fallbackSecret: null, verifyToken: "t" }, {}, "{}", false],
  ["appSecret set, valid signature", { appSecret: "s3cret", fallbackSecret: null, verifyToken: "t" }, { sig: "VALID" }, "{}", true],
  ["appSecret set, wrong signature", { appSecret: "s3cret", fallbackSecret: null, verifyToken: "t" }, { sig: "deadbeef" }, "{}", false],
  ["appSecret set, no signature", { appSecret: "s3cret", fallbackSecret: null, verifyToken: "t" }, {}, "{}", false],
  ["fallback secret matches", { appSecret: null, fallbackSecret: "fb", verifyToken: "t" }, { secret: "fb" }, "{}", true],
  ["fallback secret wrong", { appSecret: null, fallbackSecret: "fb", verifyToken: "t" }, { secret: "nope" }, "{}", false],
  ["nothing configured", { appSecret: null, fallbackSecret: null, verifyToken: "t" }, {}, "{}", false],
];
let bad = 0;
for (const [label, config, h, raw, expected] of cases) {
  const headers = new Headers();
  if (h.sig === "VALID") headers.set("x-hub-signature-256", "sha256=" + await hmacHex(config.appSecret, raw));
  else if (h.sig) headers.set("x-hub-signature-256", h.sig);
  const url = new URL("https://x.test/wa" + (h.secret ? "?secret=" + h.secret : ""));
  const req = new Request(url, { method: "POST", headers });
  const got = await authorize(req, url, raw, config);
  const ok = got === expected;
  if (!ok) bad++;
  console.log((ok ? "PASS " : "FAIL ") + label.padEnd(34) + " -> " + got);
}
console.log(bad === 0 ? "ALL WEBHOOK AUTH CASES HOLD" : bad + " FAILURES");
"""


def section(src: str, start: str, end: str) -> str:
    i = src.index(start)
    j = src.index(end, i)
    return src[i:j]


def main() -> int:
    src = SRC.read_text()

    if re.search(r"if \(!config\.appSecret\)\s*return true", src):
        print("FAIL fail-open branch still present: unset appSecret accepts any request")
        return 1

    harness = (
        "const Deno = { env: { get: (_k: string) => undefined } };\n"
        + section(src, "async function authorize", "\nasync function ingest")
        + "\n"
        + section(src, "async function hmacHex", "\nfunction timingSafeEqual")
        + "\n"
        + section(src, "function timingSafeEqual", "\nfunction safeJson")
        + "\n"
        + CASES
    )

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "wa_auth.ts"
        path.write_text(harness)
        result = subprocess.run(
            ["deno", "run", "--quiet", str(path)],
            capture_output=True,
            text=True,
        )

    print((result.stdout or result.stderr).strip())
    if result.returncode != 0:
        print("FAIL webhook auth contract broken")
        return 1
    if "ALL WEBHOOK AUTH CASES HOLD" not in result.stdout:
        print("FAIL unexpected harness output")
        return 1

    print("PASS whatsapp-webhook rejects unauthenticated messages")
    return 0


if __name__ == "__main__":
    if shutil.which("deno") is None:
        print("SKIP deno not installed")
        sys.exit(0)
    sys.exit(main())
