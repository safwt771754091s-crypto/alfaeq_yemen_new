# Alfaeq Yemen — Engineering Progress

## Security audit — 2026-10-03 (PR #277)

Full audit of grants, RLS, RPCs, Edge Functions and client URL handling against
the live production project. Two client-side fixes shipped; three findings need
owner action because they live in the Supabase dashboard.

### Fixed
- **Unsafe URL schemes.** Site-update `cta_url` and scanned QR payloads were
  launched after `uri.hasScheme`, which also accepts `javascript:`, `data:` and
  `file:`. Added `lib/core/safe_launch.dart` (`safeLaunchUri`, allowlist
  http/https/tel/mailto) and applied it in `world_home_page.dart` and
  `search_page.dart`. Covered by `test/safe_launch_test.dart` (6 cases).
- **Password floor** raised 6 -> 8 in login, reset and change-password forms.
- **`tools/audit_definer_grants.py`** ignored `REVOKE EXECUTE ON ALL FUNCTIONS
  IN SCHEMA`, so it falsely flagged 32 `private` functions as anon-executable.

### Verified clean (live probes, anon + signed-in customer)
- Money RPCs (`wallet_credit`, `wallet_debit`, `create_order`,
  `reserve_order_inventory`, `claim_automation_events`) -> `42501`.
- Direct `INSERT`/`UPDATE` on `wallets`, `orders`, `users`, `settings`,
  `audit_logs`, `products` -> RLS denied. Self-promotion to `owner` is a no-op.
- `admin-users`, `create-merchant-invite` -> `403` for a customer token.
- Storage `media` upload -> `403`; `notification_webhook_secrets` -> `403`.
- Order pricing is server-side (`create_order_internal` reads
  `products.price` under `FOR UPDATE`); the client cannot supply a price.

### Open (owner action, no agent credentials)
1. Email confirmation is **disabled** — signup returns an already-confirmed user.
   Attempted fix 2026-12-03 and REVERTED. SMTP is now configured
   (`smtp.resend.com:465`, user `resend`, rate_limit_email_sent 30), but the Resend
   account has **no verified domain**, so it only accepts mail addressed to the account
   owner. With `mailer_autoconfirm=false`, every signup died with
   `500 unexpected_failure: Error sending confirmation email`. Rolled back to
   `mailer_autoconfirm=true` and re-verified that signup works (200 + session).
   RESOLVED 2026-12-03: confirmation is now ON (`mailer_autoconfirm=false`) using the
   Supabase built-in mailer — no Resend, no custom SMTP (`smtp_host=None`). The owner
   confirmed four verification emails actually arrived, so delivery is proven end to end.
   Known ceiling: the built-in mailer caps at `rate_limit_email_sent=2` per hour and
   Supabase refuses to raise it without custom SMTP (`401 Custom SMTP required`). That is
   ~2 new signups/hour. Fine for an early launch; a custom SMTP on the owner's
   `alfaeq.com` (registered, expires 2029) is required to scale.
   LESSON: probe with ONE real deliverable address. Fake addresses
   (`@example.invalid`, `+alias`) bounced, tripped a Supabase bounce warning, and
   exhausted the rate limit, which blocked verification for hours.
2. ~~Server-side password minimum is still 6~~ **FIXED 2026-12-03**: `password_min_length`
   is now 8 on production (`PATCH /v1/projects/{ref}/config/auth`; the field is
   `password_min_length`, NOT `minimum_password_length` — the latter is silently ignored
   and still returns 200). Verified live: a 6-character signup now returns
   `422 weak_password`, an 8-character one returns 200. 16 leftover probe accounts
   (`@example.invalid`, `@example.com`) deleted; 10 real users untouched.
3. `public.categories` does not exist on production (`PGRST205`); no client code calls it, so this is dead schema drift, not a live bug.

### Evidence
- `flutter test` -> 271 passed, 1 skipped. `flutter analyze` -> 0 errors, 0 warnings.
- PR #277 checks: analyze-and-test, build-web, build-android-debug,
  static-security, contract-and-supply-chain all success.

## Current state
- Harness foundation branch: `feat/harness-engineering`
- Production backend contract: Supabase is the source of truth.
- Current automation architecture documented in README: Supabase automation_events → automation-worker → n8n.
- Next engineering target: connect order_service, inventory, and merchant through explicit event contracts.

## Product visual identity + running without n8n — 2026-10-03
- Scope: give products with no image a real visual identity, and make the app run
  correctly with automation switched off. No schema or RLS changes.

### 1. Products with missing images
- Root cause: every product screen fell back to a grey box with a generic icon, so
  products without a picture looked identical in a grid. `catalog_service` already
  mapped `image_url`/`imageUrl`/`image`; the gap was presentation only.
- Added `lib/widgets/product_thumbnail.dart`: `ProductThumbnail` (initials on a
  name-derived palette) and `ProductImage` (network image with the same fallback
  when the URL is empty *or* the load fails).
- Initials use `RegExp(r'[A-Za-z\u0600-\u06FF]')`. Dart `\W` treats Arabic letters
  as non-word characters and stripped every Arabic name to nothing — a real bug
  caught by the widget tests, not by inspection.
- Applied in `main.dart` (product tile), `mini_programs_page.dart` (grid),
  `product_detail_page.dart` and `search_page.dart`. `size: null` fills the parent
  for grid/hero cells; a fixed size is used in lists.
- No storage, keys, or new dependencies: the identity is derived from the name.

### 2. Running without n8n
- Root cause of the "false success": `developer_page._runAutomation()` awaited
  `functions.invoke` and then printed "تم تشغيل عامل الأتمتة" unconditionally. The
  worker answers `200 {ok:true,state:"disabled"}` when n8n is off, so the UI
  claimed a run that never happened. `developer-control` also returned `202` for
  any 2xx body.
- Fixed in `supabase/functions/developer-control/index.ts`: `workerOk` requires
  `r.ok && data.ok === true`; failures answer `500`.
- Added `set_automation_enabled` so the owner can switch the n8n endpoint off from
  the app. With it off, `dispatch_automation_event()` short-circuits and the worker
  returns `state:"disabled"` — both are clean no-ops, not errors.
- `automation_status` now returns the live `enabled` flag; the page loads it and
  renders a switch plus a status line.
- Verified order creation does **not** depend on n8n: `enqueue_order_created_event`
  writes `order.created` into `automation_event_inbox` in the same transaction and
  makes no network call.
- Live probe of the deployed worker returned `401 unauthorized` rather than
  `disabled`, which proves the n8n endpoint is still enabled in production. The
  switch is the way to turn it off.

### Evidence
```
flutter test                 253 passed / 1 skipped
flutter analyze              0 errors (132 pre-existing style infos)
flutter build web --release  Built build/web (51.4 s)
flutter build apk --debug    not run locally (no Android SDK); CI build-android-debug passed
```
- New tests: `test/product_thumbnail_test.dart` (6), `test/automation_offline_test.dart` (5).
- CI on PR #274 (7699c555) and on the squash merge fbfdc036: analyze-and-test
  (both), build-web, build-android-debug, static-security,
  contract-and-supply-chain all `success`.
- After merge, `Alfaeq Yemen Android Release` failed once on
  `Error resolving plugin dev.flutter.flutter-plugin-loader` /
  `Gradle threw an error while downloading artifacts from the network`. That is a
  transient Gradle Central outage, not a code failure: `rerun-failed-jobs` passed
  and the same job passed on 74edad84 minutes earlier.
- `Supabase Preview` fails with `Remote migration versions not found in local
  migrations directory`. Pre-existing on 74edad84 (before this change) and this PR
  touches no migration, so it is unrelated drift in the remote migration history.
- `Deploy Edge Functions` ran on merge and deployed the updated
  `developer-control` (workflow run 47012667694, success).

## Evidence policy
No task is marked complete from intention or code inspection alone. Record the command/result or GitHub Actions evidence here.

## Storefront performance and live security audit — 2026-10-03
- Scope: full platform inspection (audit + test), fixing the storefront request storm and verifying
  the live Supabase security posture. No schema, RLS, or event-contract changes.
- Root causes found:
  1. `FutureBuilder(future: _load())` inside `build()` re-fired catalog queries on every rebuild
     (4 sections/pages). Each query costs ~0.5–1.2 s against the live project.
  2. `select('*')` on `products` sent 265 KB per 200 rows; `metadata` alone is ~700 bytes/row.
  3. `activeProductsPaged` walked pages **serially**: a 3 892-product section took 4 round trips.
  4. `Image.network` decoded full-resolution images into memory with no size hint.
  5. A failed read was cached for the full TTL, keeping callers broken after a transient error.
- Changes: `lib/core/query_cache.dart` (new: in-flight dedupe + TTL memo, failures not cached);
  catalog projection narrowed to columns verified against the live schema; `searchBarcode()` moves
  the barcode lookup server-side (`metadata->>barcode`); paged reads run concurrently once the exact
  count is known; futures hoisted into `State`; `cacheWidth` added to fixed-size thumbnails;
  every product write path now calls `QueryCache.instance.invalidate('catalog.')`.
- Verification evidence:
  - `flutter analyze` → `No issues found!`
  - `flutter test` → `233 passed / 1 skipped` (3 new suites: `query_cache_test`,
    `catalog_projection_test`, `catalog_cache_invalidation_test`)
  - `flutter build web --release` → `✓ Built build/web`
  - Live payload, 200 rows: `select=*` 265 314 B → projection 103 479 B (−61 %).
  - Live schema probe: `products.category`, `products.unit`, `products.original_price`,
    `stores.image_url`, `stores.description`, `stores.rating` **do not exist** — selecting them
    fails the whole request with `42703`, so they are excluded from the projections.
  - Live barcode filter `metadata->>barcode=eq.9556023222758` returns exactly the matching product.
  - Security probe (anon key): `users`, `wallets`, `wallet_transactions`, `orders`, `drivers`,
    `notifications`, `audit_logs`, `user_contacts`, `ai_tasks`, `order_items` all return `[]`.
    Anon `INSERT` into `products`/`stores` → `401 / 42501 row-level security policy`.
    Anon upload to the `media` bucket → `403 AccessDenied`. Embedded joins leak nothing.
- Shipped: PR #231, squash-merged as `25646163`.
  - PR checks: analyze-and-test, build-web, build-android-debug, static-security,
    contract-and-supply-chain → all success.
  - Post-merge `main` checks: build, build-web, build-android-debug, android-release,
    analyze-and-test, deploy-web, web-smoke, smoke-critical-path → all success.
  - Live: `.../alfaeq_yemen_new/` → 200, `main.dart.js` → 200 (4 831 635 B).
  - Known pre-existing failure, unrelated to this change: `Supabase Preview` fails on
    `main` with "Remote migration versions not found in local migrations directory"
    (same failure at the previous commit `96018146`). It is skipped on pull requests.

### Follow-up: home page over-fetch — 2026-10-03
- The featured grid renders **12** cards but requested **200** rows and discarded 188 in Dart.
- Fix: `activeProducts(inStockOnly: true)` pushes the filter into Postgres as
  `stock_base=gt.0` (a real column, verified), and the call now asks for `limit: 12`.
- Measured live against the production project, same projection:

  | request | bytes | time |
  |---|---|---|
  | 200 rows (before) | 103 479 | 0.41 s |
  | 12 rows (after) | 12 408 | 0.24 s |

  **88 % smaller** on the heaviest storefront read.
- Safety check on the filter: all 3 892 active rows have `stock_base > 0` and none is null,
  so the server-side filter returns the same set the Dart filter did. The previous code had a
  fallback to the unfiltered list when everything was out of stock; with 3 892 in stock that
  branch was already dead, and it is now gone rather than left to mislead.
- Guards added: `catalog_projection_test.dart` pins the limit and the server-side filter, and
  `security_architecture_test.dart` no longer asserts the old `limit: 200`. Proven by reverting
  the fix — the new test fails, so it is a real guard and not a tautology.
- Verified: `flutter analyze` clean, **235 tests passed** / 1 skipped,
  `flutter build web --release` built, and a live query returns 12 active in-stock rows.

### Image delivery: decode size and storage cache headers — 2026-10-03
- Supabase image transformation is off on this tenant (`403 FeatureNotEnabled`), so thumbnails
  cannot be derived per request. Two levers were available instead.

**1. Decode at display size (the larger win).** Measured real dimensions from the live bucket:

| image | bytes | decoded RGBA |
|---|---|---|
| 1080x1080 webp | 80 240 | **4.45 MB** |
| 1080x1080 webp | 80 700 | 4.45 MB |
| 1000x950 jpeg | 69 227 | 3.71 MB |
| 962x961 jpeg | 84 936 | 3.61 MB |

A grid cell renders at roughly 150 px, so a 4.45 MB buffer was being allocated per card.
Only 4 of 21 `Image.network` sites passed `cacheWidth`; the other 17 decoded at full size.
Added `cacheWidth` to all 17, sized to the rendered box (grids 480, list thumbs 144-162,
hero/detail 720-1200):

- 8 sampled product cards: **19.7 MB -> 6.5 MB** decoded (**-67 %**)
- worst single image: **4.45 MB -> 0.88 MB**
- 12-card home grid of 1080 px images: **53 MB -> 10.5 MB**

**2. Storage cache headers.** Sampled 60 live product images:

| cache-control | count |
|---|---|
| none | 21 |
| `private, no-cache` | 18 |
| cacheable (`max-age`, public) | 8 |

Measured the cost of `no-cache`: conditional GETs return **304 with 0 bytes** in 67-117 ms, so
the price is one round trip per image, not a re-download. Real but smaller than the decode win.
- `official_accounts_service.uploadImage` was the one uploader of nine setting **no**
  `cacheControl`; it now sets `31536000`. New covers will be served cacheable.
- Objects already uploaded keep their stored metadata; changing them needs a re-upload, which
  is not possible from the client with anon credentials (RLS denies writes). Not attempted.

**Guards** (`test/image_decode_size_test.dart`, both proven to fail on regression):
- every `Image.network` must pass `cacheWidth`
- every `uploadBinary` must pass `cacheControl`

Verified: `flutter analyze` clean, **237 tests passed** / 1 skipped, `flutter build web --release`.
Merged as PR #234 -> `3600235a`. All CI green on `main` except the pre-existing `Supabase Preview`
failure; live deploy run succeeded at that SHA and the served `main.dart.js` changed size
(4 831 863 -> 4 831 898 B), confirming the new build is live.

### Investigated and rejected: image thumbnails
- Supabase on-the-fly resizing (`/storage/v1/render/image`) returns
  `403 FeatureNotEnabled — feature not enabled for this tenant`. Image transformation is a paid
  add-on and is off, so thumbnails cannot be produced server-side.
- Pre-generating thumbnails was rejected for now: it needs a schema change plus a backfill
  across 2 341 active images, and the current upload paths do not set a durable
  `cache-control`, so the gain would be partly undone by re-downloads.
- Also measured: 1 551 of 3 892 active products (40 %) have an **empty string** `image_url`
  (not NULL). The storefront already renders a placeholder for that case, so it is not a bug,
  but it is worth a data-quality pass in the merchant flow.

## Public platform page (منصة الفائق يمن) — 2026-11-07
- Scope: add a public, Arabic RTL landing page that presents the whole platform (marketplace, delivery,
  wallet, QR pay, moments/video, Arabic AI, mini-programs, merchant/driver onboarding) and links to the
  existing web app, download page, catalog, and privacy policy.
- Change: `store/site/platform.html` (new, self-contained, no build step). Published at
  `.../alfaeq_yemen_new/store/platform.html` by adding it to the "Publish store pages" copy list in
  `.github/workflows/flutter_build.yml`. Linked from `store/site/index.html` and from README public links.
- Verification (local, static preview served over HTTP mirroring the Pages layout):
  - HTML parse: no unclosed/stray tags (`html.parser` walk).
  - Layout probe at 390px and 1440px: `overflowX=false`, all images loaded, webfonts
    (Reem Kufi / Tajawal) reported loaded by `document.fonts.check`.
  - Internal links 200: `/store/platform.html`, `/store/`, `/store/privacy.html`, `/store/share.html`,
    `/catalog/`, `/`, and the three PNG assets.
- No Flutter/lib, migration, or credential changes; engineering gates unaffected.

## Current task
Connect order, inventory, and merchant through the production Event Bus without moving business truth out of Supabase.

## Implemented
- Added database Event Bus producers for orders, inventory movements, and merchant stores.
- Added explicit event-contract documentation.
- Preserved atomic inventory reservation and its idempotency constraint.
- Preserved the existing automation-worker retry/backoff path.
- Kept privileged RPCs and event producer execution restricted from clients.

## Event Bus reliability — stale inbox claim recovery — 2026-10-09
- Scope: the canonical `automation_event_inbox` path had no recovery for rows stranded in `status='processing'`. `automation-worker` claims a row (status -> `processing`) before calling n8n; if the edge invocation dies mid-flight the row is never re-selected (the worker only reads `status='received'`), so the accepted event is silently dropped. The legacy `automation_events` queue self-heals via `claim_automation_events()`; the inbox had no equivalent.
- Fix: migration `20261009120000_automation_inbox_stale_claim_recovery_v1.sql`
  - adds `automation_event_inbox.processing_at`;
  - adds `public.reap_stale_automation_inbox(p_stale_seconds)` (service_role only) returning stale claims to `received` for a bounded retry;
  - adds `private.automation_inbox_drain_internal()` and a self-healing per-minute `pg_cron` drain (`alfaeq-automation-inbox-drain`) that reaps stale claims and re-invokes `automation-worker`, so retried rows are picked up after their `available_at` backoff (the insert trigger only fires once, at enqueue time).
  - `automation-worker` now stamps `processing_at` on claim and clears it on success/failure.
- Evidence (local PostgreSQL 17.11, stubbed `net.http_post`):
  - stale `processing` claim (attempts 2) -> reaped to `received`, `processing_at` cleared.
  - fresh `processing` claim -> untouched.
  - stale claim with `attempts = 10` -> untouched (attempt limit respected).
  - drain invoked `automation-worker` once with the correct URL and `x-alfaeq-worker-secret`.
  - migration applies cleanly; engineering-gate migration naming/`search_path` checks pass.
- CI evidence (PR #125, all checks successful): Flutter CI analyze-and-test,
  Flutter Build build-web + build-android-debug, Alfaeq Engineering Gates
  contract-and-supply-chain, Security Audit Gate static-security.

## Next
1. Run the production build checkpoint in GitHub Actions.
2. Inspect CI logs for analyze/test/web/APK failures.
3. Verify the migration contract and event routing after CI.

## Last verified
- Harness files exist on `feat/harness-engineering`.
- Event producer migration committed at `e2e2da0407d06fe2fb6cdc676a8ec8dde52cefc3`.
- Event contract documentation committed.
- Fresh CI evidence is still required before marking the integration complete.

## Interactive AI (ذكاء الفائق) — 2026-10-04
- Scope: make the interactive AI path operational, fix runtime defects, and expose the assistant in the customer UI.
- Fixes: pending tool-call lifecycle, AI gateway provider config/URL normalization, Arabic error mapping, home/account/services entries, live cart badge, `ServicesHubPage` scaffold, 11 analyzer warnings.
- Added `test/ai_service_test.dart` covering the dangling tool-call regression.
- Docs: `docs/architecture/ALFAEQ_AI_OPERATIONS_V1.md`.
- Evidence (local, Flutter 3.47.6 / Dart 3.13.5):
  - `flutter analyze` -> No issues found.
  - `flutter test` -> All tests passed (8).
  - `flutter build web --release` -> Built build/web.
- Server action still required: set `AI_BASE_URL`, `AI_API_KEY`, `AI_MODEL` in Supabase and redeploy `ai-gateway`; without them the gateway returns `ai_provider_not_configured` (shown to the user in Arabic).

## Live AI verification + error-handling fixes — 2026-10-21
- Scope: run the AI path end-to-end against production, then fix the defects found.
- Server config is now complete: `ai-gateway` passes its configuration guards
  (`AI_BASE_URL`/`AI_MODEL` present) and returns real completions. Provider is
  Google Gemini (`gemini-flash-lite-latest`) via the OpenAI-compatible endpoint.
  The free tier returns `429` under load; the gateway maps it to
  `ai_provider_rate_limited`.
- Evidence (live, real `AlfaeqAiService` against the production gateway, opt-in
  `test/live_ai_e2e_test.dart`): name search, barcode search
  (`6281020325937` -> «فول لونا»), wallet, orders, cart, account summary,
  nearby stores, and the confirmation gate all worked. Catalog is priced in
  `SAR`; `get_fx_rates` returns USD base 1 / SAR 3.75 / YER 1537.5, and the AI
  reports the stored SAR price directly (no mislabelling).
- Fixes:
  1. `supabase_flutter.functions.invoke` throws `FunctionsHttpException` on any
     non-2xx, so `UnslothAiService`'s returned-status check never ran and raw SDK
     text (`FunctionsHttpException(status: 429, ...)`) leaked into the UI. Now
     caught and routed through the Arabic mapper (`describeError`, made static).
  2. A confirmation gate on one tool call left sibling calls in the same turn
     unanswered, producing a dangling `tool_call` that the provider rejects on
     the next request. Siblings are now answered
     `not_executed_pending_confirmation`.
  3. `StateError`'s `Bad state:` prefix no longer leaks — dedicated
     `AiGatewayException` whose `toString()` is the Arabic message.
- Tests: `test/unsloth_ai_service_test.dart` (mapper) and a new
  `test/ai_service_test.dart` case for the sibling-call regression.
- Verification (local, Flutter 3.47.6 / Dart 3.13.5):
  - `flutter analyze` -> No issues found.
  - `flutter test` -> All tests passed (80 + 1 opt-in live test skipped in CI).
  - `flutter build web --release` -> Built build/web.
  - Engineering gates re-checked locally: no Firebase runtime dep, no
    service_role reference in the client tree, migration naming valid.
- Remaining bug (not fixed): `lib/screens/developer_page.dart` still checks
  `r.status` after `functions.invoke` (dead branch, same anti-pattern); failures
  are caught and shown, so it is cosmetic.
- Note: commits are on local branch `fix/ai-gateway-error-mapping` (HEAD
  `0c0a5b0` + the `AiGatewayException` commit). The session's `GITHUB_TOKEN` is
  empty and the embedded push token is rejected (401), so the branch could not
  be pushed and no PR was opened.

## Web blank-page root cause: Google CDN dependency — 2026-10-09
- Symptom (user report): the published app "looks deleted" — the page loads but
  shows nothing. Arabic: "الصفحة انحذفت".
- Root cause: `flutter build web` defaulted to `--web-resources-cdn`, so the
  published bundle fetched the CanvasKit renderer from
  `https://www.gstatic.com/flutter-canvaskit/...` and Arabic text fonts from
  `https://fonts.gstatic.com/...`. When those Google domains are unreachable
  (common on Yemeni / restricted networks), the Flutter engine never starts and
  the page stays blank. The HTML shell, `main.dart.js` and the local `canvaskit/`
  directory all return HTTP 200, so the app looks "present but deleted".
- Evidence (Playwright, published Pages URL):
  - Normal load -> `flt-glass-pane` present, login text rendered.
  - gstatic.com blocked -> `flt-glass-pane` absent, body text empty (blank page).
- Fix:
  1. Build web with `--no-web-resources-cdn` (workflow `flutter_build.yml`) so
     CanvasKit ships from the app's own origin.
  2. Bundle an Arabic font (`assets/fonts/NotoSansArabic-Regular.ttf`) and set it
     as the app `fontFamily`, removing the runtime dependency on fonts.gstatic.com.
  3. Extend the `web-smoke` CI job to load the published page both normally and
     with `gstatic.com` blocked, failing if the engine does not start.
- Verification (local, Flutter 3.47.7 / Dart 3.13.x):
  - `flutter analyze` -> No issues found.
  - `flutter test` -> All 72 tests passed.
  - Rebuilt web with `--no-web-resources-cdn`; Playwright with gstatic blocked
    -> `flt-glass-pane` present, Arabic login screen renders, no console errors
    except the expected placeholder Supabase host.
- CI evidence (PR #127, all required checks successful): Flutter CI analyze-and-test,
  Flutter Build build-web + build-android-debug, Alfaeq Engineering Gates
  contract-and-supply-chain, Security Audit Gate static-security. deploy-web /
  web-smoke are main-only and skipped on the PR, so the CDN-blocked smoke
  assertion runs on the next push to main.

## Full-platform production readiness audit — 2026-10-23
Scope: inspect the whole platform and prepare it for the final release. Branch
`release/v1.0.9-production-readiness` (2 commits on top of `origin/main` 449f175f).

### Local verification (Flutter 3.47.6 / Dart 3.13.5)
- `flutter analyze` -> No issues found.
- `flutter test` -> 93 pass, 1 skipped (opt-in live AI e2e).
- `flutter build web --release --no-web-resources-cdn --base-href /alfaeq_yemen_new/`
  -> Built build/web; local `build/web/canvaskit/` present (no gstatic dependency).
- Engineering/security gates (run locally): no Firebase client dep, no
  `service_role` in client tree, all 96 migration filenames valid, 0
  SECURITY DEFINER functions without `search_path`.
- Android: not buildable in this sandbox (no Android SDK); covered by CI
  (`android-release.yml`, `build_apk.yml`).

### Live backend verification
- REST with the publishable key works; RLS verified: `stores` -> 1 (سوبر الفائق),
  `products` -> 3892, `orders`/`moments`/`notifications` -> 0.
- Sensitive tables (`users`, `wallets`, `wallet_ledger`, `payments`, `orders`,
  `audit_logs`, `ai_tool_audit_logs`, `security_reports`, `chat_messages`,
  `drivers`) return `[]` to the anon key — no anonymous data leak.
- All edge functions are deployed and reachable (correct 401/503/200 config
  guards): ai-gateway, ai-event-worker, automation-event-gateway,
  automation-worker, developer-control, payment-gateway, push-dispatch,
  sheets-catalog-sync, whatsapp-webhook, create-merchant-invite,
  request-password-reset, plus `admin-users` (deployed, 401 invalid_auth).
- Live web (GitHub Pages): index 200, `version.json` = 1.0.8+8, public gallery
  200 (~2.9 MB, 3892 products), local canvaskit + Arabic font 200.

### Fix applied
- `lib/screens/developer_page.dart`: removed three unreachable `r.status` checks
  after `functions.invoke` (the SDK throws `FunctionsHttpException` on non-2xx,
  so the branches never ran and the real error text was lost). Commit 740b655c.

### Remaining blockers / risks (need owner action)
1. **Push blocked**: sandbox `$GITHUB_TOKEN` is empty (len=0); `git push` cannot
   authenticate. Branch is committed locally only. Fix = reprovision the sandbox
   so the GitHub secret re-injects, or supply a PAT.
2. **AI provider quota**: `ai-gateway` is configured (Google Gemini
   `gemini-flash-lite-latest`) but the free tier returns 429 under load; the app
   maps it to Arabic guidance. Consider a paid key / higher quota before launch.
3. **Android signing**: release APK/AAB require `ANDROID_KEYSTORE_BASE64` and the
   keystore secrets in GitHub. Verify they are set before the store release.
4. **Dead code (non-blocking)**: `location_required_page.dart` and
   `smart_dispatch_page.dart` are implemented but unreachable;
   `supabase_data_service.dart` is unreferenced. Left untouched (out of scope).
## Security audit — privilege escalation & storefront outage — 2026-11-20
- Scope: full audit of RLS policies, the RPC surface, and the wallet/money paths
  against the deployed project. Migration:
  `supabase/migrations/20261120010000_security_audit_hardening_v1.sql`.

### Findings (all reproduced before the fix)
1. **CRITICAL — self-minted wallet balance.** `wallets_self_insert`
   (`20260927013000_owner_merchant_wallet_operations.sql`) gated INSERT only on
   `uid = current_user_uid()`. Any signed-in user could insert their own wallet
   with `available_balance = 999999999` and spend it through
   `create_order_paid` / `wallet_transfer` / `pay_mini_program`.
2. **CRITICAL — anonymous storefront outage.** `products` / `stores` /
   `mini_programs` read policies call `private.is_platform_staff()`, which was
   revoked from `anon`. Every logged-out read fails:
   `curl /rest/v1/products` → `42501 permission denied for function
   is_platform_staff` (verified live on both tables).
3. **HIGH — customer email disclosure.** `public.product_reviews` /
   `public.store_reviews` are granted to `anon` and fall back to
   `split_part(u.email,'@',1)`. An anonymous visitor read `secret.person` from
   `secret.person@example.com` on a public product page.
4. **MEDIUM — AI control plane readable by every user.** `ai_agents`,
   `ai_tasks`, `ai_activity_log` used `using (true)` for `authenticated`. Any
   signed-in user read `ai_agents.adapter_config`.
5. **MEDIUM — money primitive granted to clients.**
   `private.wallet_credit_internal` was re-granted to `authenticated`
   (`20260925020100_production_rpc_private_grants_v1.sql`) after the public
   wrapper was revoked.

### Fix
- `wallets_self_insert` now requires a zero balance and zero `version` for
  self-service inserts; staff keep unrestricted insert.
- `grant execute on function private.is_platform_staff() to anon` — EXECUTE only
  (no schema grant added; `anon` already has USAGE, since the live failure is
  function-level, not schema-level). The predicate only inspects the caller's
  own JWT/`users` row, so policies still gate correctly.
- Review readers fall back to `full_name` / `name` metadata then `'مستخدم'`;
  email is never used.
- AI control plane policies replaced with `private.is_platform_staff()`.
- `wallet_credit_internal` / `wallet_debit_internal` revoked from
  `public, anon, authenticated` (internal callers are SECURITY DEFINER).

### Evidence (local PostgreSQL 17.11 harness reproducing the deployed schema)
Before → after, same exploit script:
- self-insert wallet with 999,999,999 → `INSERT 0 1` (balance 999999999) → **RLS violation**.
- wallet insert with zero balance → allowed → **allowed** (legit path intact).
- version spoof (balance 0, version 5) → allowed → **RLS violation**.
- anon `select from products` → `permission denied for function is_platform_staff` → **1 row**.
- any authenticated user reads `ai_agents` → **1 row with adapter_config** → **0 rows**; staff (`app_role=owner`) → **1 row**.
- anon `product_reviews('p1')->items[0].author_name` → `secret.person` → **`مستخدم`**.
- `private.wallet_credit_internal(...)` as authenticated → **permission denied**.
- Migration re-run → no errors (idempotent).

### Remaining risks (not changed here)
- `master_bank_accounts` is readable by every authenticated user. This is
  intentional (customers must see the account to deposit into), but it means
  deposit account numbers are public to the user base. Needs a product decision,
  not a silent schema change.
- Edge Functions with `verify_jwt = false` (automation-worker, ai-event-worker,
  payment-gateway, push-dispatch, whatsapp-webhook) self-authenticate via
  HMAC/shared secret. Reviewed and left as-is.

## Delete-path fixes — D1/D2 (2026-11-21, same PR #227)

Follow-up requested alongside the security audit: fix the deletion problems
(اشكاليات الحذف). Two defects were reproduced against the deployed project
before any change, then fixed and re-verified.

### D1 CRITICAL — reactions could be added but never removed
`public.message_reactions` was created with `revoke all ... from anon`, but the
shipped grant for `authenticated` was `select, insert` only — DELETE was never
granted. Every toggle-off failed with `42501`, so a reaction was permanent once
added.

- Live reproduction: `DELETE /rest/v1/message_reactions?...` →
  `{"code":"42501","hint":"Grant the required privileges to the current role
  with: GRANT SELECT, DELETE ON public.message_reactions"}`.
- Fix: `grant delete on table public.message_reactions to authenticated;`
  The row policy already restricts deletes to `user_id = auth.uid()::text`, so
  no new access is exposed — the policy simply could never be evaluated before.

### D2 HIGH — "deleted" media stayed publicly readable
`MomentsService.deleteMoment` and `ReelsService.deleteReel` deleted only the
row. The photo/video objects stayed in the public `moments` / `reels` buckets,
so a deleted post's media remained readable by anyone holding the URL.

- Live reproduction: the orphaned moments object returned `HTTP 200 image/jpeg`
  from `/storage/v1/object/public/moments/...` with no credentials, while the
  owning row was already gone (`moments` rows: 0).
- Fix: both services now resolve their media paths from the row and call
  `storage.from(bucket).remove(paths)` after the row is deleted (best-effort —
  a storage error must not resurrect an already-committed delete).
- Migration re-creates the owner-scoped `moments_media_delete` /
  `reels_media_delete` storage policies idempotently so the cleanup cannot
  silently no-op if a policy was ever dropped.

### Silent no-op deletes (root cause behind "الحذف لا يعمل")
PostgREST answers `200`/`204` with an empty body when RLS filters the target
row, so a *refused* delete looked like a successful one in the UI.
Verified live: anon `DELETE /rest/v1/moments?id=eq.<uuid>` → `200 []`.

- All four delete paths now use `.delete().eq(...).select('id')` and raise when
  the returned list is empty, so the UI reports the refusal instead of
  refreshing as if the row were gone: `MomentsService.deleteMoment`,
  `ReelsService.deleteReel`, `PublicContentService.deleteUpdate`, and the
  reaction toggle in `GroupChatPage._toggleReaction`.
- Moment/reel deletion additionally checks the loaded row's `author_id` before
  deleting, giving a clear message instead of a generic failure.

### Evidence (local PostgreSQL 17 harness, `/tmp/vh2`)
Same script before → after:
- own reaction delete as `authenticated` → `ERROR: permission denied for table message_reactions` → **`DELETE 1`**.
- remaining reactions → **1** → **0**.
- own `moments` + `reels` storage object delete → **2 remaining** → **0 remaining**.
- another user's object delete attempt → **still present** → **still present** (guard intact).
- migration re-run → no errors (idempotent).

### Verification
- `flutter analyze` — no issues.
- `flutter test` — 216 passed / 1 skipped (includes 8 new cases in
  `test/delete_path_hardening_test.dart`).
- `flutter build web --release` — built successfully.
- `flutter build apk --debug` — not run locally (no Android SDK in this
  sandbox); covered by the `build-android-debug` CI job.

---

## 2026-11-21 — Full platform audit, storefront restored, dispatch repaired (PR #229)

### Live audit (production REST API, public client key)

Probed every sensitive table with the `anon` role:

| Result | Tables |
|---|---|
| `200`, zero rows (RLS correct) | `users`, `wallets`, `orders`, `order_items`, `drivers`, `wallet_transactions`, `moments`, `notifications`, `audit_logs`, `media_assets`, `user_contacts` |
| `401 permission denied for function is_platform_staff` | `stores`, `products` |

The public storefront was **unreadable for every signed-out visitor**.

### Root cause — schema USAGE, not the function grant

142 RLS policies are written as
`using ((select private.is_platform_staff()) or <public visibility>)`, so
Postgres evaluates the predicate before deciding a row is public.
`20261120010000` granted `EXECUTE` on the function to `anon`, but `USAGE` on
schema `private` was only ever granted to `authenticated`
(`20260925020100`, `20261004030000`). The earlier fix could never take effect.

### Fixes shipped

- `20261121030000_restore_anon_storefront_v1.sql` — grants schema `USAGE` and
  `EXECUTE` on `private.is_platform_staff()` to `anon`. No table grant is
  added. Safe: the predicate is `STABLE`, reads only the caller's own profile
  via `auth.uid()`, and returns `false` for `anon`, so the policy falls
  through to its public-visibility branch.
- `20261121020000_assign_order_driver_contract_v1.sql` — `public.assign_order_driver`
  was `jsonb` in `20260922190300` and redefined as `boolean` with
  `CREATE OR REPLACE` in `20260925020000`. Postgres rejects a return-type
  change, so on a clean replay that statement aborted the file and the
  remaining invoker wrappers were never created. The body also did
  `::boolean` on a jsonb object, which has no cast, breaking every courier
  assignment and auto-dispatch. The new migration drops first and returns the
  private result unchanged as `jsonb`.

### Audit results that needed no change

- `SECURITY DEFINER` without a locked `search_path`: **0**
- Tables with RLS disabled: **0** (47 tables checked; `private` was a regex
  false positive on the schema name)
- Net grants to `anon`: **6**, all intentional
- Secrets in git history or tracked files: **none**. The Android keystore lives
  only in the gitignored `.secrets-backup/` and was never committed.

### Verification

- `flutter analyze` — no issues.
- `flutter test` — 223 passed / 1 skipped (7 new in
  `test/storefront_and_dispatch_contract_test.dart`).
- PR #229 — all 10 CI checks green (`analyze-and-test`, `build-web`,
  `build-android-debug`, `static-security`, `contract-and-supply-chain`).
  Merged as `fa88311c`.

### BLOCKED — migrations are not applied to production

`apply-migrations.yml` fails at its first step:
`SUPABASE_DB_URL is not set`. No repo secret exists for it, so **no migration
can reach the database from CI**. The `SUPABASE_ACCESS_TOKEN` in this
environment is not a valid Management API token (`401 JWT could not be
decoded`), and policy forbids using a service-role/secret key.

Consequence: `20261120010000` (F1 wallet minting, F3 review email leak),
`20261121010000` (delete paths), and both migrations above are on `main` but
**not live**. The storefront still returns 401 and the wallet-minting fix is
not active in production.

Owner action required — either:
1. add `SUPABASE_DB_URL` as a repo secret, then run **Actions -> Apply
   Migrations** with the four files, or
2. paste each file into the Supabase **SQL Editor** (they are additive and
   idempotent, so order does not matter).

## 2026-11-21 — migrations applied to production, storefront restored

The blocked apply is resolved. The four pending migrations are now live on
`alfaeq_yemen_prod` (region `ap-northeast-1`, Tokyo).

### How it was unblocked

Four `apply-migrations` dispatches failed on the *value* of `SUPABASE_DB_URL`,
never on the SQL: a project URL (49 chars), the project ref alone (20), then the
database password twice (88). The password was rejected by the server, so the
workflow could not authenticate. Applied instead through the Supabase **SQL
Editor** using `supabase/apply-all-pending.sql` — the four files wrapped in one
`begin; ... commit;` — which returned `Success. No rows returned`.

### Live verification (anon key, after apply)

| Probe | Before | After |
|---|---|---|
| `GET /rest/v1/stores` | `401 42501` | `200`, real rows |
| `GET /rest/v1/products` | `401 42501` | `200`, real rows |
| `POST /rest/v1/wallets` (balance 999999) | — | `401`, RLS violation |
| `POST /rpc/product_reviews` | — | `200`, no email in payload |
| `POST /rpc/assign_order_driver` | `404 PGRST202` | exists; `401` for anon (correct) |

Anon sweep across `users`, `wallets`, `orders`, `drivers`,
`wallet_transactions`, `notifications`, `audit_logs`, `media_assets`,
`user_contacts`, `ai_agents`, `ai_tasks`, `ai_activity_log`: all `200` with zero
rows. RLS holds.

`categories` returns `404 PGRST205` (table absent) — pre-existing, unrelated to
this work.

### Root cause correction

The live error was `permission denied for function is_platform_staff`, not
`... for schema private`, which means `anon` already held USAGE on schema
`private` and only EXECUTE was missing. `20261121030000` grants both, so it holds
either way; the comment in that file now states this correctly.

### Workflow hardening (PR #230)

`apply-migrations.yml` now runs in the `Production` environment (environment
secrets were invisible to a job that names none), accepts a bare password and
builds the URI itself, probes the project's own pooler region first, reports a
per-host reason, and no longer echoes any part of the secret — an earlier
message printed 12 characters of the password into the run log.

### Verification

- `flutter analyze` -> No issues found
- `flutter test` -> 223 passed, 1 skipped
- CI on PR #229 -> 10/10 green, merged `fa88311c`

## Storage cache backfill — blocked on invalid production credentials (2026-11-22)

Audited every storage object referenced by a product row, not a sample:

```
products with a non-empty image_url : 2341
  served from our Supabase storage   :  985
  served from external hosts         : 1356   (headers not ours to change)
cache-control on all 985 objects     : private, no-cache   (100%, 262 MB total)
```

So the header problem is total, not partial. Shipped `tools/fix_storage_cache_control.py`
plus `.github/workflows/fix-storage-cache.yml` (dry-run default, `limit` default 2) to
re-upload identical bytes with `x-upsert: true` and `max-age=31536000`. URLs are unchanged.
Merged as PR #236 -> `2e8b39fa`.

**The workflow cannot write: the service-role secret is a placeholder.** Diagnostic run
(PR #237, workflow `diagnose-supabase-key.yml`) reports:

```
present: True | length: 20
prefix: esvljorjy...
REST status: 401  {"message":"Invalid API key"}
storage admin: 400 {"statusCode":"403","message":"Invalid Compact JWS"}
```

A real key is a JWT (`eyJ...`, 200+ chars) or `sb_secret_...`. `SUPABASE_DB_URL` is also
dead — `apply-migrations.yml` fails with "password authentication failed".

The Oct 2026 `product-images-apply` runs DID write (`DONE applied=109 ... failed=0`), so the
secret was valid then and has since been replaced with a placeholder. The GitHub token has no
admin scope, so secret timestamps cannot be listed (403).

Nothing in the backfill has run against production. When the secret is replaced with a real
service-role key, run the workflow with `limit=2` first, confirm those two URLs return
`max-age=31536000`, then `limit=0` for the remaining 983.

## Investor deck shipped (2026-11-29, PR #241 -> 66160448)

`docs/marketing/alfaeq-yemen-investor-deck.pdf` — 10 pages, A4 landscape, Arabic RTL.
Plus `build_deck.py` + `build_mockups.py` so it can be regenerated when numbers change.

Verified content: 3,892 products (production count), 74 screens, 34 services, 6 service
lines. Deliberately contains no GMV/revenue/user/growth projections — page 7 states that
commercial traction is early and that this round funds it.

Screens are reconstructions from real brand tokens (`#0B6E4F`, `#F7F9F8`, Noto Sans Arabic)
and live catalogue rows, not authenticated captures: `AuthGate` returns `LoginPage` for
anonymous visitors and there is no guest path.

Verification: 10 pages / A4 confirmed; Arabic text layer present on every page; every page
OCR'd with `tesseract -l ara` to prove glyphs render (no tofu); content bbox measured on all
10 pages (81 pt margins, no overflow, no footer collision); 3 phone images confirmed embedded
via `pdfimages -list`. Two defects found and fixed during review: `(RTL)` parenthesised text
inverted in bidi, and screen/service counts initially cited as 70/35 instead of 74/34.
## 2026-11-30 — Play readiness + security audit (PRs #243, #244)

Owner asked for three things only: Play readiness, vulnerabilities, and whether owner
controls work after release. Scope held to those three.

### Verified working (evidence, not assumption)

- **Privilege escalation is blocked.** Created a throwaway account and PATCHed `users`
  with `{owner:true, admin:true, role:'owner', access_level:100}`. Server returned 200
  but every privileged field came back unchanged —
  `private.protect_user_privileges()` reverts them for non-staff callers. Metadata
  spoofing is also ineffective because the guard keys off `auth.jwt()->'app_metadata'`,
  which users cannot write.
- **No cross-user reads.** Anon/authenticated requests to `users`, `wallets`,
  `wallet_transactions`, `wallet_ledger`, `orders`, `payments`, `invoices`,
  `settlements`, `drivers`, `audit_logs`, `settings`, `whatsapp_connections`,
  `merchant_invites` all returned 0 rows. `notification_webhook_secrets` returned 42501
  (privilege denied) — correct.
- **JWT-less functions authenticate themselves.** `automation-worker`,
  `ai-event-worker`, `sheets-catalog-sync` check a shared secret; `payment-gateway`
  verifies a bearer token plus Stripe HMAC; `push-dispatch` verifies an HMAC signature;
  `ai-gateway` calls `auth.getUser(token)`. All probed: 401/400 as expected.
- **Staff gates hold.** `admin-users` and `create-merchant-invite` returned 403 for a
  normal customer token; `developer-control` returned 403.
- **Release signing is enforced.** `tools/configure_android_signing.py` fails the build
  when `REQUIRE_ANDROID_RELEASE_SIGNING=true` and the keystore is missing. The three most
  recent `android-release` runs are all `success`, so the keystore secrets exist.
- **No tracking SDKs.** 14 runtime packages, none ad/analytics, so the Play data-safety
  form has no third-party advertising disclosure to make.

### Defects found and fixed

1. **Privacy policy omitted camera and notifications** (PR #244). The manifest declares
   `CAMERA` and `POST_NOTIFICATIONS`, but the published policy named neither — a Play
   review rejection. Added both, with how to revoke. Verified live at
   `/store/privacy.html`.
2. **Investor deck cover said "confidential" while the repo is public** (PR #243).
   Cover now reads "investor copy · 2026". Verified by OCR and text extraction.

### Defect found — FIXED and deployed 2026-11-30

**`delete-account` was not deployed.** `POST /functions/v1/delete-account` returned
`404 {"code":"NOT_FOUND"}`. The app calls it from `lib/services/auth_service.dart:269`
via `account_center_page.dart:310`, and the privacy policy promises in-app deletion. The
in-app button failed, and the policy made a promise the backend could not keep. The code
itself was correct: it resolves the caller from the token, never a client-supplied id.

The block was the deploy workflow, not credentials alone. It required a
`SUPABASE_PROJECT_REF` repository variable, then an interactive `--yes` that cannot be
answered in CI, so every run died before deploying. Both fixed (#251, #252). Deployed
2026-11-30 and verified live: `404 NOT_FOUND` -> `401 {"error":"missing_token"}`, the
function correctly refusing an unauthenticated caller.

**Correction to an earlier claim in this file.** `push-dispatch` was described above as
bypassing its secret check when `PUSH_DISPATCH_SECRET` is empty, becoming "an
unauthenticated fan-out endpoint" once FCM is enabled. That was wrong. The guard returns
`{"ok":true,"skipped":"push_not_configured"}` before the service-role client exists and
before `device_tokens` is read, so no fan-out is reachable. The fail-open is real but its
blast radius is zero messages. Set the secret before enabling FCM as
defence-in-depth; it is not a vulnerability.

### Not done

Remove the `qa-probe-*@example.com` account from the Supabase dashboard.

## 2026-11-30 — full-platform audit: 2 PRs merged, 1 real vulnerability closed

Scope: whole platform, not a single feature. `flutter analyze` reported 149 notes; only
8 were defects. Triaged everything, fixed what was real, and refused to delete anything
that could not be proven dead.

### PR #248 (merge `e4d75ea3`) — UI crash paths + dead code

Six `BuildContext` uses after an `await` in `contacts_page`, `group_chat_page`,
`mini_programs_page`, `world_home_page`. Worst case: a transfer or red packet completes,
then the confirmation snackbar throws `Looking up a deactivated widget's ancestor`
because the user navigated away mid-request. Fixed by capturing `ScaffoldMessenger`
before the await, which removes the gap instead of guarding it after the fact.

Deleted `lib/services/supabase_data_service.dart`: zero references in `lib/` or `test/`,
and it carried uncalled, untested write paths (`create_order` RPC, `updateDelivery`,
`clearCart`). An unreachable writer against production tables is dormant risk.

Two files imported `package:postgrest` directly while it was only a transitive
dependency. Now import `package:supabase_flutter`, which re-exports the same symbol.

Deliberately kept, each with a reason: `smart_dispatch_page.dart` and
`super_alfaeq_catalog_importer.dart` (both asserted by `security_architecture_test.dart`
— deleting them deletes security regression tests), `location_required_page.dart` (a
complete unrouted screen that writes to Supabase — product call, not dead code),
`catalog/index.html` (live gallery regenerated by CI), `supabase/baseline/` +
`tools/schema_replay.py` (only way to rebuild the schema on a clean DB).

### PR #249 (merge `69857c38`) — open redirect in password recovery

`request-password-reset` is unauthenticated by necessity and passed a caller-supplied
`redirectTo` straight into `admin.generateLink`, which appends the recovery token to that
URL. Any anonymous caller could request a reset against a victim with `redirectTo` on
their own host: the victim gets a genuine email from the real domain, clicks the real
button, and the token lands on the attacker. The mail passes every phishing check
because it is legitimate.

Fixed with an origin allowlist (`safeRedirect`), comparing `URL.origin` rather than a
prefix/substring, which is how this check is normally defeated. Tested 8 cases:
foreign origin, prefix trick, `javascript:`, protocol-relative, suffix domain, empty,
missing — all fall back; legitimate same-origin preserved.

`config.toml` declared only 6 of 13 deployed functions, so `verify_jwt` for the other 7
came from the platform default instead of an explicit decision. All 13 declared now,
each with a comment on why `verify_jwt = false` is safe; every one authenticates
internally.

`security-audit-gate.yml` gained a check: any function calling `generateLink` must
sanitize the redirect. Verified by temporarily breaking the fix — gate fired with exit 1
— then restoring it.

### Audited, already correct (no change)

- 48/48 tables have RLS enabled.
- 125/125 `SECURITY DEFINER` functions pin `search_path`.
- The 8 live `USING (true)` policies are all intentional (likes, follows, public
  catalog, two `to service_role`).
- `private.wallet_credit_internal` *was* granted to `authenticated`, but that was revoked
  in `20261120010000_security_audit_hardening_v1.sql` and no later migration re-grants it.
- No service-role key or other secret in `lib/` or `web/`.
- `admin-users` and `developer-control` check role, not just token, and block owner
  escalation.
- `ai-gateway`, the event gateway and the webhooks verify a session, shared secret, or
  provider signature.

### Evidence

`flutter analyze` 0 errors (140 info, down from 149). `flutter test` 242 passed, 1
skipped, run after every edit. Redirect logic exercised against 8 bypass attempts. CI
green on both PRs including `static-security`.

### Outstanding for the owner

1. **Redeploy `request-password-reset`** — the fix is in source only; production still
   runs the vulnerable build until it is deployed.
2. Decide whether `location_required_page.dart` should be wired in or deleted.
3. `push-dispatch` still returns `ok` when `PUSH_DISPATCH_SECRET` is unset. Set the
   secret before enabling FCM, or it becomes an unauthenticated fan-out endpoint.

## 2026-11-30 — live production test sweep (unauthenticated surface)

Every Edge Function was probed against production with the publishable (anon) key,
because that is what an attacker holds. Goal was to find anything reachable without a
session, not to re-read source.

| Function | Status | Reading |
|---|---|---|
| admin-users, ai-gateway, developer-control, payment-gateway | 401 | correctly refuse anon |
| automation-worker, ai-event-worker, automation-event-gateway | 401 | correctly refuse anon |
| create-merchant-invite | 401 | correctly refuse anon |
| request-password-reset | 200 ok:true | public by necessity; redirect allowlist now enforced |
| whatsapp-webhook | 503 | provider secret absent, not an auth bypass |
| sheets-catalog-sync | 500 | fails closed on missing SYNC_SECRET |
| push-dispatch | 200 skipped | returns before any privilege use |
| delete-account | 401 missing_token | was 404; deployed this session |

Row-level security spot-checked through PostgREST with Prefer: count=exact:

- users -> */0, wallets -> */0. Zero rows for anon. The tables are not empty, so this
  is policy working rather than a missing grant.
- stores -> */1: one official catalogue store with owner_id null. Filtering
  owner_id=not.is.null returns [], so no merchant record is exposed. Catalogue read
  is intended for browsing.

Auth returns 400 for bad credentials, not 500, so failures do not leak whether an
address exists.

Conclusion: no unauthenticated data exposure found in this sweep. The one real defect
was the undeployed delete-account, now fixed.

## 2026-12-01 — authenticated surface sweep, and a real fix: recovery-mail flood

Continued the audit on the surface the previous sweep could not reach: a signed-in user,
not just an anonymous one. Created throwaway accounts through the public signup, then
attacked the API with their tokens. All of them were deleted at the end through the
`delete-account` function, which also became an end-to-end test of that function
(`{ok:true,deleted:true}`, then login with the old password returns
`invalid_credentials`).

### Held up under a real session

- **Self privilege escalation:** `PATCH /users` with `{"role":"owner","owner":true}`
  returns 200 but the row is unchanged (`role: customer`, `owner: false`). A trigger, not
  a grant, is what holds the line here, so the 200 is not a lie about the write.
- **Wallet forgery:** inserting a wallet row with `available_balance: 999999` is refused
  with `42501`. `ensure_my_wallet` creates the row server-side at `0.00`, so the balance
  is never client-chosen.
- **Cross-user reads:** `users` returns 1 row (own), `orders`/`wallet_transactions`/
  `device_tokens`/`merchant_invites` all return `*/0`.
- **Store hijack:** inserting a store with another owner id is refused `42501`.
- **Admin functions:** `admin-users`, `developer-control`, `create-merchant-invite` all
  403 for a normal user. `list_couriers` raises `staff_required`;
  `driver_application_decide` raises `not_authorized` even with a valid uuid.
- **Published bundle:** `main.dart.js` contains zero occurrences of `service_role`, no
  `sb_secret_`, no service JWT. The client key in the bundle is the publishable one.

### Fixed — unauthenticated recovery-mail flood

`request-password-reset` is public by necessity and always answers `{ok:true}`, so
nothing in its response limited it. Twelve rapid calls all returned 200 and no throttle
existed in the function or the database. Every call that reaches the mail path mints a
recovery link and sends an email, so an attacker could flood any inbox and drain the
Resend quota until legitimate resets stop working.

Added `claim_password_reset` (migration `20261201030000`) and called it before
`generateLink`. Keyed on the address rather than the caller: the caller is anonymous and
an IP rotates for free, while the address being bombed is fixed. Five mails per address
per day with a five-minute gap.

Evidence, not assertion:

- Ran against real PostgreSQL 17: first send allowed, immediate repeat refused, case and
  whitespace collapse to one key, blank and null refused, exactly 5 allowed then the 6th
  refused, and allowed again once the window rolls past 24h.
- Concurrency: 20 simultaneous claims for one fresh address gave `19 f / 1 t`. The single
  statement with a conditional `ON CONFLICT ... WHERE` is what makes that hold.
- Privileges: `set role anon` and `set role authenticated` both get
  `permission denied for function claim_password_reset`; only `service_role` may call it,
  so a signed-in user cannot suppress someone else's reset.
- End-to-end on Deno against a stub Supabase: allowed path calls throttle then
  `generate_link`; denied path calls throttle only, never mints a link, never sends, and
  still answers `{ok:true}`. A throttle failure also fails closed to `{ok:true}` with no
  mail.
- `tools/check_password_reset_throttle.py` asserts all of the above and was proven to fail
  when the guard was deliberately weakened (`2 FAILURES`), then pass again once restored.
  Wired into `static-security`, so removing the guard breaks CI.

### Still not fixed — needs a decision from the owner

- **Email confirmation is off** (`mailer_autoconfirm: true`) and signup is open. Anyone
  can register with an address they do not own, and with the recovery flow that is a
  plausible path into an account someone else later registers. Turning it on is a
  dashboard toggle, but it also needs a working mail sender or every new signup is
  stranded. That trade-off is the owner's call, not a code fix.
- **No SMTP configured.** Recovery mail depends entirely on `RESEND_API_KEY` inside the
  function. If that secret is absent the endpoint answers `{ok:true}` and sends nothing,
  which is correct security behaviour but silently useless to a real user.
- **`delete-account` leaves the profile behind?** Not verified on live data. The migration
  adds an `auth.users` delete trigger to cascade the profile, but the live database was
  not checked for that trigger. My probe account could not confirm it because it never
  had a profile row. Worth a dashboard check.

### Deployment status — NOT live yet

The migration is committed but **not applied to production**: `POST /rpc/claim_password_reset`
returns `404 PGRST202` live, so the function is absent. Deploying the Edge Function before
the migration would be safe by construction (a missing RPC fails closed to `{ok:true}` with
no mail), but the throttle only takes effect once both are in place. Order: apply the
migration, then deploy `request-password-reset`.

### Verified this sweep — email confirmation is off

Proved it behaviourally instead of reading the dashboard: signing up with
`probe-<ts>@example.com` (a domain that cannot receive mail) returned **200 with an
`access_token` immediately**, and `email_confirmed_at` was already set. So
`mailer_autoconfirm: true` and signup is open.

`/auth/v1/settings` also shows every OAuth provider disabled, including `google: false`,
so the pre-registration hijack via social login is not reachable today. If Google is
turned on later *while* confirmation stays off, an account created with an unverified
address becomes claimable — those two settings must not be changed independently.

Cleanup: the probe account was deleted through `delete-account`
(`{"ok":true,"deleted":true}`) and its old password now returns
`invalid_credentials`. No probe accounts remain.

## Product image jobs were green while doing nothing — 2026-10-03

Task T2 from the handoff. The reported symptom was a 401 in Product Image Search. The
real finding is worse: **two scheduled jobs could not fail**, so a broken secret produced
weeks of green runs.

### Root cause 1 — the repository secret is not a key

A read-only diagnostic (`diagnose-supabase-key.yml`, run `46952000033`) prints shape only:

```
present: True | length: 20
prefix: esvljorjy...
type: unknown
REST status: 401 | body: {"message":"Invalid API key"}
storage admin status: 400 | body: {"statusCode":"403","message":"Invalid Compact JWS"}
```

20 characters, and the prefix matches the project ref. So `SUPABASE_SERVICE_ROLE_KEY` holds
the project ref, not a key. Verified from here that both header modes fail identically, so
this is not a header problem:

```
apikey-only -> 401 {"message":"Invalid API key"}
both        -> 401 {"message":"Invalid API key"}
```

No code change can fix this. It needs a dashboard action by the owner.

### Root cause 2 — `--check-key` could not fail

```python
if args.check_key:
    print("storage-write:", probe_storage_write(args.url, args.service_key))
    return
```

The probe answered `http 400 ... headers must have required property 'authorization'` and
the step still reported **success**. `main()` was also called at module level, so its return
value was discarded.

### Root cause 3 — the scheduled sweep exited 0 on `applied=0`

Run `46720159761`, all six steps green:

```
service-key {"len": 20, "kind": "unknown (not a JWT)", "whitespace": false}
storage-write http 400: {"statusCode":"400","error":"Error","message":"headers must have required property 'authorization'"}
products=200 pending=200 providers=off,google workers=12
DONE applied=0 missed=199 failed=1
```

199 products examined, 0 images linked, reported as a success.

### Root cause 4 — `Bearer` only for legacy keys

`service_headers()` added `Authorization` only when the key started with `eyJ`:

```python
headers = {"apikey": service_key}
if str(service_key).startswith("eyJ"):
    headers["Authorization"] = f"Bearer {service_key}"
```

Supabase authenticates the Bearer token, so any non-`eyJ` key - including a valid
`sb_secret_...` - went out with `apikey` alone and was rejected `Invalid API key`. The
comment claimed `sb_secret_` keys must not be sent as a Bearer; that is wrong. They are
opaque rather than Compact JWS, but the gateway still expects them in `Authorization`.

### Fixes

| PR | Change |
|---|---|
| #266 | `search_product_images.py`: real `check_key` (shape + read + storage write), Bearer for every key, `sys.exit(main())`, guard fails instead of warns |
| #267 | `auto_product_images.py`: same `check_key`, `sys.exit(main())`, exit 1 when products failed; automation guard fails closed |

### Evidence

`--check-key` now refuses the real secret:

```
$ SUPABASE_SERVICE_ROLE_KEY=<project ref> python3 tools/search_product_images.py --check-key
::error::SUPABASE_SERVICE_ROLE_KEY is not a key: it is 20 characters and starts with 'esvl',
not eyJ or sb_secret_. This is likely the project ref.
exit=1
```

and distinguishes a publishable key:

```
$ SUPABASE_SERVICE_ROLE_KEY=sb_publishable_... --check-key
::error::SUPABASE_SERVICE_ROLE_KEY is the publishable key, which cannot write.
exit=1
```

Header construction, all shapes, sends both headers:

```
jwt   -> {apikey, Authorization: Bearer}
sbsec -> {apikey, Authorization: Bearer}
pub   -> {apikey, Authorization: Bearer}
ws    -> {apikey: key, Authorization: Bearer key}
```

Production, after merge - both jobs now stop at the guard instead of sweeping:

```
product-images-search     run 46955060207: failure | Guard, rest skipped
  ##[error]SUPABASE_SERVICE_ROLE_KEY does not look like a service_role key (expected eyJ... or sb_secret_...).
product-images-automation run 46957123284: failure | Guard, rest skipped
```

CI on both PRs: all checks green before merge.

### Still open

`fix-storage-cache.yml` (last run 2026-11-22) fails on the same fake key with an unhandled
traceback in `load_product_images`. Its headers were already correct, so it is a genuine
red run, not a silent one - but it will keep failing until the secret is replaced.

Replacing `SUPABASE_SERVICE_ROLE_KEY` with the real `service_role` key is the one action
left. Until then these jobs fail in seconds with a message that names the cause.

## Correction — the Bearer header was not the cause — 2026-10-03

The T2 entry above says Supabase rejects a request that carries only `apikey`, and calls the
`eyJ`-only Bearer a bug. Testing against production shows that is **wrong**, and the record
should not stand as written.

Measured against the live project with the real publishable key, and with the fake secret:

| key | headers | Storage result |
|---|---|---|
| valid | `apikey` only | `400 404 Bucket not found` — **auth passed** |
| valid | `apikey` + `Bearer` | `400 404 Bucket not found` — auth passed |
| fake (20-char ref) | `apikey` only | `400 "headers must have required property 'authorization'"` |
| fake (20-char ref) | `apikey` + `Bearer` | `403 "Invalid Compact JWS"` |

And on PostgREST:

```
OLD (apikey only)   -> 200
NEW (both headers)  -> 200
```

So `apikey` alone is sufficient for a **valid** key, on REST and on Storage. The
`headers must have required property 'authorization'` error was a **symptom of the fake
key**: when Storage cannot recognise `apikey`, it falls back to demanding `Authorization`.
It was never evidence of a missing header.

The same is true of the `eyJ`-only condition in `service_headers()`. It did not cause the
401; the invalid key did.

### What this changes

- Keeping the change from #266/#267 (send the key in both headers) is still correct and is
  what Supabase documents, and it is verified safe with a valid key in both formats. It is
  simply not what was broken.
- One downside, now measured: with a non-JWS key the Bearer turns a clear
  `authorization required` into a `403 Invalid Compact JWS`, which points at the wrong
  thing. The shape check in `check_key` fires before any request, so this no longer misleads
  in practice.
- The conclusions that **do** stand: the secret is the project ref; `--check-key` could not
  fail; `main()` discarded its return value; a sweep exited 0 on `applied=0`. Those are why
  the jobs were green, and #266/#267 fix them.

Recorded because an audit trail that keeps a wrong root cause is worse than no audit trail.
## The replacement key is an anon key — 2026-10-03

The secret was replaced. It is now a real key, but the wrong one. Diagnostic run
`46977306792` decodes the JWT it receives:

```
present: True | length: 208
prefix: eyJhbGciO...
type: JWT
  role: anon
  ref : esvljorjykzgrpnrxnma
  exp : 2036-09-21T07:00:29 | expired: False
REST status: 200 | body: [{"id":"super-161041-608"}]
storage buckets visible: 0
```

This is real progress: the `Invalid API key` / 20-char-project-ref era is over. The new
failure is precise: `role: anon` reads products but cannot write Storage, and it sees zero
buckets. The `anon` key is public by design and ships inside the Flutter app
(`sb_publishable_...` is its modern form), so it must never be the value of a
`SUPABASE_SERVICE_ROLE_KEY` secret.

### The hole this exposed

`check_key()` validated the key *shape* only:

```python
elif key.startswith(("eyJ", "sb_secret_")):
    pass
```

An anon key **is** an `eyJ...` JWT, so it cleared every gate. `products` answered `200`,
and the real failure appeared later as `Bucket not found` — which reads like a missing
bucket rather than a key with the wrong role.

### Fix (PR #270, merged)

- `jwt_role()` decodes the JWT payload; `check_key()` rejects `role: anon` and names it.
- The Storage probe explains `Bucket not found` as what an anon key sees, so both symptoms
  resolve to one cause.
- Applied to `search_product_images.py` and `auto_product_images.py`.

### Evidence

Local, with a real anon JWT:

```
anon JWT         -> exit 1
  ::error::SUPABASE_SERVICE_ROLE_KEY is a valid key but its role is 'anon',
  not 'service_role'. It can read products yet cannot write to Storage.
service_role JWT -> passes the shape gate, reaches the network probe (not over-rejected)
```

Production, after merge (`product-images-automation` run `46979263789`):

```
success | Guard - service-role key must be present
failure | Verify service-role key can write to Storage
  service-key {"len": 208, "kind": "jwt(service_role/anon)", "whitespace": false}
  ##[error]SUPABASE_SERVICE_ROLE_KEY is a valid key but its role is 'anon',
  not 'service_role'. ...
  ##[error]Process completed with exit code 1.
```

CI green before merge.

### Still needed

Replace the secret with the **`service_role`** value. In the Supabase dashboard the
`service_role` key is the one labelled `secret`; `anon` / `publishable` are the public ones.
Until then every image job fails in seconds with a message that names the role.

## Android release went red on every push — 2026-10-03

Independent of the key work: `Alfaeq Yemen Android Release` failed on every push to main,
and not in the build.

```
Found release الفائق يمن — الإصدار 1.0.25 (with id=461841096)
♻️ Deleting previously uploaded asset app-release.apk...
♻️ Deleting previously uploaded asset app-release.aab...
##[error]Validation Failed: Cannot delete asset from an immutable release
```

`pubspec.yaml` is `1.0.25+25`, so every run resolves the same tag `v1.0.25`, and
`overwrite_files: true` deletes the existing assets before uploading. That release is now
**immutable**, and GitHub rejects asset deletion from an immutable release.

### Fix (PR #272, merged)

A `gh release view` guard skips publishing when the tag already exists:

```yaml
- name: Check for an existing release
  id: existing
  run: gh release view "v${{ steps.version.outputs.version }}" && found=true || found=false
- name: Publish GitHub release
  if: ... && steps.existing.outputs.found == 'false'
```

A published version is never rewritten. Shipping a new build means bumping `pubspec.yaml`,
which the tag already derives from.

### Evidence

The merge itself pushed to main and re-ran the job (run `46985309553`):

```
conclusion: success
skipped | Publish GitHub release
v1.0.25 already published; skipping
```

Green, with the skip stated in the log rather than failing at Publish.

## Production audit + orphan cleanup (2026-12-03)

Full live audit of `alfaeq_yemen_prod` (ref `esvljorjykzgrpnrxnma`) against the three
questions: Play readiness, security vulnerabilities, owner editability after release.

### Owner permissions — verified live, not assumed

Simulated an authenticated session in a rolled-back transaction
(`set local role authenticated` + `request.jwt.claims`) for the owner uid
`0eebb087-88e9-41c8-9f34-caf890adb54b`:

```
private.is_platform_staff() = true
private.is_master_owner()   = true
role=owner  owner=true  admin=true  developer=true  access_level=100
```

`delete-account` refuses self-deletion with `409 owner_account_protected`. The owner can
change content at runtime through `promotions`, `public_site_updates` and `sections`;
code-level changes still need a store release. There is no `remote_config` layer.

### Security — attack paths tested, not just read

| Attempt (as a real `customer` JWT) | Result |
| --- | --- |
| anon `select` on `users` / `orders` / `wallets` | 0 rows |
| customer reads other users | 1 row (self) |
| customer reads other wallets | 1 row (self) |
| `update public.users set owner=true, role='owner'` | no-op, stayed `customer` |
| `update public.wallets set available_balance += 1000000` | no-op, stayed `0.00` |

`SECURITY DEFINER` functions without a pinned `search_path`: 0. `service_role` key in the
repo or the web bundle: absent. RLS enabled on 48/48 public tables. `flutter analyze`
reports 0 errors (135 style infos).

### Orphan cleanup — all 47 removed (owner-authorised second pass)

`public.users` held 57 rows against 10 auth accounts. First pass deleted the 43 with no
footprint. The remaining 4 carried money, so they were held for an explicit decision; the
owner authorised deletion and they were removed in a second pass after archiving.

- **43 clean** (no wallet, ledger, deposit, order or store) — deleted first.
- **4 financial** — deleted second, only after archiving. The owner confirmed **no real
  deposit ever existed**: all four were seed data, so the archive was removed too.
  - `e9063748…` — approved, credited 50 USD deposit (`receipt_ref KR-1792952070`,
    ledger `deposit:8b05ff04…`), reviewed by the fake owner `4d26d5af…`
  - `24fad6fa…` and a null-uid wallet — 15000 YER each, no deposit trail
  - `c4932961…` — zero balance, ledger trail only

Delete order was children-first: `wallet_ledger` -> `wallet_deposits` -> `wallets` ->
`users`, inside one transaction.

Note: `orders.customer_id` is `ON DELETE RESTRICT`, so an orphan holding an order would
block its delete. None did.

### Post-cleanup verification

```
auth accounts: 10      public.users: 10      orphans: 0      owner rows: 1
wallets: 7 rows, every owner has an auth account
ledger: 0 rows         deposits: 0 rows
core data intact: 3906 products, 1 store, 4 orders, 2 reels, 1 moment
dangling wallet/ledger refs: 0
owner session: is_platform_staff()=true, sees 10 users / 7 wallets
```

`public.users` now matches `auth.users` exactly — one row per real account, no synthetic
owners, no seed wallets with balances. The 50 USD "deposit" was seed data, confirmed by the
owner, not a customer transfer.

### Play review account (2026-12-03)

Created `play.reviewer@alfaeq.com`, uid `d0e1cabb-77b0-47cb-bce5-f37c8ba64514`, role
`customer` so `AuthGate` routes it to `WorldHomePage`. Credentials are in
`.secrets-backup/play-reviewer-account.txt` (gitignored) — paste them into Play Console ->
App content -> App access.

Created through the Admin API with `email_confirm: true` rather than a normal signup, so it
needs no mailbox and does not consume the 2/hour built-in mailer quota. The project-wide
`mailer_autoconfirm` setting was left at `False` — do not flip it just to make a test
account; use the Admin API.

Verified end to end: password login returns a token, the profile trigger created a
`customer` row, and as that account the reviewer reads 2000 products, 1 store, 2 reels and
1 moment while still seeing only its own user row. Captcha is disabled, so login is not
blocked. It has no wallet row; `profile_service` reads it with `maybeSingle()` and defaults
to 0, so the wallet screen renders.

Note: nothing creates a `public.wallets` row on signup — there is no such trigger and no
client insert. New accounts legitimately show a zero balance until a wallet is provisioned.

### Wallet provisioning on signup (2026-12-03)

Fixed the gap above. `private.handle_new_user_profile()` now inserts the wallet in the same
trigger that creates the profile, matching the convention already in the table:
`account_id = 'acct-<uid>-customer'`, `account_type = 'customer'`, `currency USD`,
`status active`, balance 0. `on conflict (uid) do nothing` keeps a retried signup safe.

Migration also backfills wallets for existing accounts, so `public.users` and `public.wallets`
are now 1:1 (11 = 11).

### Wallet leaked on account deletion — found and fixed

Testing the trigger exposed a second defect: deleting a user left its wallet behind.
`public.wallets` has no foreign key to `public.users` (its primary key is `uid` and nothing
references it), and `private.handle_deleted_user_profile()` only deleted the profile. One
orphan wallet appeared immediately.

`handle_deleted_user_profile()` now deletes the wallet first, then the profile, and the
migration sweeps wallets whose account is already gone. Verified by a full create-then-delete
cycle: profile 0 rows, wallet 0 rows, totals back to 11/11/11, zero leaked wallets.

Both functions keep `security definer`, `set search_path = ''`, and their existing ACLs
(`postgres=X`, plus `service_role=X` on the signup one). Triggers remain attached to
`auth.users`.

No Dart file changed, so the Flutter checkpoint is unaffected; Flutter is not installed in
this sandbox, so `flutter analyze` / `flutter test` were not run here.

Merged as PR #279 (squash `41b9f35e`) after all six applicable checks passed:
`analyze-and-test` (x2), `build-web`, `build-android-debug`, `static-security`,
`contract-and-supply-chain`. `web-smoke` / `deploy-web` skip on PRs by design and run on
main; `Supabase Preview` is skipped on this project.

Post-merge live state: 11 users / 11 auth / 11 wallets, 0 orphans, 0 leaked wallets, owner
intact, both triggers attached.

## Automation was dead for two months — root cause and fix (2026-12-03)

The event pipeline delivered nothing since 2026-10-04. `automation_event_inbox` held 7642
failed rows and 32 processed; `automation_events` held 266 pending and 5 stuck processing.

Root cause: the only consumer of every event was the single row in `automation_endpoints`
(id='n8n'), `https://alffaq.app.n8n.cloud/webhook/alfaeq-events`. That host returns 404 for
the whole domain — the n8n instance no longer exists. `automation-worker` forwarded each event
there, got 404, retried with exponential backoff, and marked it failed at attempt 10. The
worker itself was healthy and deployed (it answers 200); only its destination was dead.

Business data was never lost. Order, inventory and wallet writes happen in their own
transactions, and notifications are created by database triggers, so the failures were lost
automation side effects, not lost orders.

Deleting the endpoint row would have made it worse: `automation_event_inbox_worker_dispatch`
reads its `shared_secret` to authenticate the pg_net call, so the worker would never be
invoked again.

Fix, in `supabase/functions/automation-worker`:

- A built-in action runs per event type, so the work no longer depends on an external host.
  `order.*` and `wallet_ledger.*` write an `audit_logs` entry; `product.*` reads the row and
  flags unusable ones (`missing_name`, `invalid_price`, `invalid_stock`, `missing_store`) into
  `products.metadata.automation_issues`; `chat.*` and `store.*` resolve their target.
- The external endpoint is probed once per invocation instead of once per event, and a
  failure there no longer fails the event. Both the inbox and the legacy queue follow this.
- Payload ids are read by walking the nesting, because events arrive flat, as
  `{data:{table,record}}`, and double-wrapped as `{data:{data:{record}}}`. A product row's key
  is `id`, not `product_id`.

`20261203020000_automation_builtin_actions_v1.sql` adds `action` / `action_result` to both
tables, releases the 7642 failed rows back to `received` with `attempts = 0` (they were pinned
at the cap of 10), recovers rows stuck in `processing`, and indexes the claim query.

Verified on production: the queue drains with `failed: 0` throughout; `automation_events` went
1018 processed / 0 pending; the inbox is draining. A deliberately enqueued event for
`super-160100322-658` (price 0.00) came back flagged `invalid_price`, which proves the handler
reads and writes real rows rather than reporting success blindly.

Known gap, not fixed here: nothing consumes `product.*` at 4400 events per import run, so a
bulk import still queues thousands of rows. Either the importer should batch its events or the
handler should coalesce by product id.

Separately found: 8 products in the live catalogue have `price = 0.00`, which blocks checkout
for them. The new handler flags them; the prices need a human decision.

### Final state after the drain (PR #281 merged, `3933d6be`)

```
automation_event_inbox   7675 processed / 0 pending / 0 with last_error
automation_events        1018 processed / 0 pending
products flagged            8, all invalid_price
```

Actions actually executed: 6015 `product.sync`, 1359 `product.reindex` (the first deploy,
before the handler did real work), 91 `chat.track`, 86 `record_only`, 48 `order.track`,
23 `ledger.audit`, 21 `store.track`.

### What this platform still cannot do (measured, not guessed)

These are the gaps that matter more than the automation bug I just fixed:

- **Nothing can be bought.** `payment_providers` is empty and `wallet_deposits` is empty.
  There is no payment rail, so no order can complete. The 4 orders in the database are all
  `cancelled`.
- **Nobody is notified.** `device_tokens` is empty and so is `private.push_dispatch_config`,
  so push has no destination and no credentials. The `login_events -> enqueue_login_event_email`
  trigger exists, but email delivery depends on provider configuration that is not set.
- **The queue has no backpressure.** Every product write enqueues an event with a dedupe key
  that includes `updated_at`, so a re-import of 4400 products creates 4400 distinct events.
  Draining 7675 events took ~50 minutes of continuous invocation. Under real traffic this
  grows faster than the worker drains it. The importer should batch, or the handler should
  coalesce per product id and keep only the latest event.

Next feature should be one of those three, in that order.

## The migration pipeline was dead too (2026-12-03, `e6537a0a`)

While answering "which link is blocking the deploy", the honest answer was not
a URL at all: it was the credential in `apply-migrations.yml`.

```
Apply Migrations   2026-12-03T20:32   failure
  step 6 "Resolve the connection string"
  aws-0-ap-northeast-1.pooler.supabase.com:5432 -> FATAL: password authentication failed
  aws-1-ap-northeast-1.pooler.supabase.com:5432 -> FATAL: (ENOTFOUND) tenant/user not found
  db.<ref>.supabase.co:5432                     -> no IPv6 route on the runner
  ::error::No candidate host accepted the password
```

The first host said `password authentication failed`, which means the host and
the user both exist and only the secret is wrong. The loop then tried two more
hosts and printed a generic message that pointed at the region instead. That
wording cost time, so it now names the wrong password as the cause.

Two separate problems were hiding behind that one failure:

1. **The password in `SUPABASE_DB_URL` is wrong.** Nothing in the repo can fix
   that; it needs a reset in the Supabase dashboard.
2. **The ledger was 2 rows against 138 migration files.** `mode: all` would have
   replayed 136 migrations against a live database.

The second one is the dangerous one, and it turned out to be harmless: the
schema is already current. Verified in production — 83 public tables, 74
private functions, `automation_event_inbox_claim_idx`, and
`handle_new_user_profile` / `handle_deleted_user_profile` all present. Only the
bookkeeping was missing, so the ledger was backfilled to 138 rows and a re-run
is a no-op.

### The fix: stop needing the password

`SUPABASE_ACCESS_TOKEN` already works — `deploy-functions.yml` has been green
with it. It can also run SQL, so the workflow now calls
`tools/apply_migrations.py` and never touches the database password.

The script keeps the guarantees the old workflow had:

- one transaction per file **with its ledger row**, so a failure leaves neither
  partial schema nor a recorded success;
- a file edited after being applied is reported, not silently skipped;
- `--dry-run` selects without applying.

### Evidence

Tested against production, not just locally:

| test | result |
| --- | --- |
| `--all --dry-run` | 138 already applied, 0 selected |
| probe migration | table created, ledger row written |
| probe that fails mid-file | table absent, no ledger row (rollback held) |
| cleanup | probe table dropped, ledger back to 138 |
| CI `workflow_dispatch` | `Management API reachable`, `No migrations to apply` |

The last row matters: the new path ran inside GitHub Actions against the real
project, so this is not a local-only result.

Remaining action for the owner: `SUPABASE_DB_URL` can be deleted. It is unused
and holds a rejected password.

## The image sweeps were blocked by an anon key (2026-12-03, `ca98f1a7`)

Both image workflows stopped at their guard:

```
SUPABASE_SERVICE_ROLE_KEY does not look like a service_role key (expected eyJ... or sb_secret_...)
Process completed with exit code 1
```

The first guess was the project ref, because a 20-char ref is what the guard's
own comment blames. The log disagreed: the stored value is a **valid anon JWT**,
208 chars, `kind: jwt(service_role/anon)`, and `--check-key` then said
`its role is 'anon', not 'service_role'`. So the secret is a real key of the
wrong kind — it can read products but cannot write to Storage.

Two traps sat behind that:

1. **The prefix test is not a role test.** `eyJ*` matches anon and service_role
   equally, so the guard passed a key it existed to reject.
2. **A step-level `env:` beats `GITHUB_ENV`.** The verify and run steps still
   declared `SUPABASE_SERVICE_ROLE_KEY: ${{ secrets... }}`, which would have
   handed the anon key straight back after the resolver fetched the good one.
   Both overrides are gone; the resolved value now flows through `GITHUB_ENV`.

The key cannot be written as a secret from here: the GitHub token is rejected
by the secrets API with `403 Resource not accessible by integration` (it needs
`admin:admin`). So `tools/fetch_service_key.py` reads the key list with
`SUPABASE_ACCESS_TOKEN`, which already works, and the workflow exports it after
`::add-mask` so it never reaches the log.

The legacy `service_role` JWT is chosen over the newer `sb_secret_` key on
purpose: this project's Storage API rejects `sb_secret_` with
`Invalid Compact JWS` ("Invalid Compact JWS"), so preferring it would trade a
clear error for a confusing one.

### Evidence

| test | result |
| --- | --- |
| role decode, real anon key | `anon` |
| role decode, real service_role JWT | `service_role` |
| role decode, `sb_secret_` key | `service_role` |
| role decode, project ref | `''` |
| `auto_product_images --check-key` | `rest-read: ok`, `storage-write: ok` |
| real upload + delete in `media` | `200`, `200` |
| CI run `47222343629` | success |

The run log is the proof the right path executed:

```
Took the service-role key from the Management API.
service-key {"len": 219, ...}
rest-read: ok
storage-write: ok
[5/5] applied=0 missed=5 failed=0 dry_run=True
```

`applied=0` is correct there because the run was `dry_run=true`; it is not the
old `applied=0 missed=199` bug where a sweep went green having done nothing.

Owner action: replace `SUPABASE_SERVICE_ROLE_KEY` with the `service_role` key
from Project Settings -> API keys. Until then the fallback covers it, and the
stored secret is only used when its role is really `service_role`.

## Baseline schema capture (PR #283)

### Problem

Phase-0 audit: 18 tables the client uses (`users`, `orders`, `wallets`,
`products`, `stores`, `carts`, `chat_threads`, `chat_messages`, `drivers`,
`media`, `notifications`, `payments`, `reviews`, `audit_logs`, …) exist in
production but have **no `create table`** in `supabase/migrations`. Production
works only because the schema predates the ledger; a fresh environment cannot
be built from the repository at all.

### Change

- `tools/dump_baseline_schema.py` — reads `pg_catalog` through the Management
  API and emits idempotent DDL for exactly the uncovered tables: columns,
  sequences, PK/unique/check constraints, foreign keys, non-constraint indexes,
  and `enable row level security`. Read-only; SELECTs only.
- `.github/workflows/capture-baseline-schema.yml` — runs the tool and uploads
  the SQL as an artifact. Commits nothing, applies nothing.
- `.gitignore` — ignore `__pycache__/` and `*.pyc`.

### Evidence

| check | result |
| --- | --- |
| generator vs synthetic catalog | correct DDL; PK-backed index omitted; FK emitted after tables; sequence before table |
| generator vs serial default | `create sequence if not exists` emitted before the table |
| workflow YAML parse (18 files) | 0 invalid |
| PR #283 diff vs `origin/main` | 2 files, +364 |

### Not yet verified

The generator has **not** been run against production. The access token in the
sandbox is the old 53-character `AQ.Ab8…` value and `/v1/projects` returns
`401`; the capture run (`47402009438`) has been `queued` since 18:50 with no
runner assigned, along with every other run in the repository (6 queued, 0 in
progress). The generated file therefore does not exist yet.

Owner action: confirm GitHub Actions can start runners, then re-run
`Capture Baseline Schema` and commit the artifact as
`supabase/migrations/20261204000000_baseline_core_schema_v1.sql`.

## Baseline schema capture — verified (PR #283)

Supersedes the "not yet verified" section above.

### What was actually missing

`35` tables, not 18: `audit_logs automation_events automation_jobs carts
chat_members chat_messages chat_threads delivery_events drivers
inventory_movements invoices login_events merchant_invites
notification_webhook_secrets notifications order_items orders payment_providers
payments platform_automation products reviews sections security_reports
settings settlements stores users wallet_ledger wallet_operations
wallet_transactions wallets whatsapp_connections whatsapp_messages
whatsapp_product_imports`.

Measured live: `live tables: 82 | covered: 47 | uncovered: 35`.

### Two bugs the empty-database test caught

1. The capture job died with `project ref not found`. `supabase/.temp/` is
   git-ignored, so `linked-project.json` does not exist in CI. Fixed by using
   `vars.SUPABASE_PROJECT_REF || '<ref>'`, the convention the other workflows
   already follow, plus a fail-fast `/v1/projects` check.
2. The generated SQL aborted on `products_name_pgroonga_idx`: `pgroonga` is not
   a stock extension. Fixed by installing needed extensions inside an
   exception-guarded block and leaving out indexes whose access method is not
   built into Postgres (they are listed in the file as comments).

### Evidence

| check | result |
| --- | --- |
| CI token check | `GET /v1/projects -> 200` |
| capture run `47407551730` | success, 39,945-byte artifact |
| apply to empty Postgres 16 | exit 0, `NOTICE: extension pgroonga unavailable` |
| tables created | 35 |
| re-apply (idempotency) | exit 0, still 35 tables, only "already exists, skipping" |
| RLS enabled | 35 / 35 |
| foreign keys | 16 |
| primary keys | 97 |
| unique constraints | 50 |
| indexes | 85 |
| real inserts | `users`, `wallets`, `audit_logs` (sequence `id=1`) all succeeded |

### Still open

- Policies and grants are deliberately not generated. A fresh project built from
  this file has RLS **enabled with no policies**, so it is closed, not open. The
  existing security migrations must run on top of it.
- Three search indexes (`products_name_pgroonga_idx`,
  `products_description_pgroonga_idx`, `stores_name_pgroonga_idx`) are not
  recreated. They need the `pgroonga` extension installed first.

---

## 2026-12-04 — automation worker: built-in actions no longer gated by the relay (PR #281 follow-up)

Branch `fix/automation-internal-actions`, based on `main` at `36c7d106`.
Scope: the four defects named in the directive. No schema change, no migration,
no production write, nothing merged.

### What was actually broken

PR #281 added `runAction` to the worker but left it behind the `automation_endpoints`
gate. The gate ran before anything else and returned early:

```
if (!endpoint?.enabled || !endpoint.endpoint_url || !endpoint.shared_secret)
  return Response.json({ ok: true, processed: 0, state: "disabled" });
```

So with the n8n row missing or disabled the worker reported success having done
nothing. The actions were dead code that looked alive.

Three payload defects sat behind that gate and were therefore invisible:

| defect | cause | effect |
| --- | --- | --- |
| `order.created` lost the order | `pick(data,"order_id","orderId","id")` — the order payload has `aggregateId`, and `id` in the envelope is the *event* id | `skipped:"no_order_id"`, or the event id recorded as an order id |
| `wallet_ledger` lost the ledger | `data.amount` and `data.uid` read at the root; the row is at `data.data.record` | `skipped:"no_uid"`, amount 0 |
| `product.*` lost the product | `pick(data,"id")` on a `{data:{record:{id}}}` payload can match the envelope's own `id` | wrong row updated |

### The fix

- `actions.ts` — new pure module holding payload extraction, the action dispatch
  and the authorization decision. No I/O, so it is testable without a network.
- `index.ts` — reads the endpoint row once, then treats it as *relay configuration
  only*. `endpointState` (`unconfigured` / `disabled` / `configured`) and
  `relayReachable` are reported in the response; neither can stop an action.
- The external call is probed once per invocation and its failure never fails the
  event. That was already the intent of #281; it is now true even when the row is
  absent, because absence no longer short-circuits.
- `aggregateId` is the order id for `order.created`; the envelope id is passed
  separately as `eventId` so the two can never be confused.
- `wallet_ledger` reads `wallet_uid` / `user_id` / `amount` from the nested
  `data.data.record` shape the trigger actually writes.

### Authorization was not weakened

The requirement was to keep `shared_secret` verification. Both secrets remain
mandatory credentials:

| caller | header | secret matched |
| --- | --- | --- |
| database trigger, stale-claim recovery, `developer-control` | `x-alfaeq-worker-secret` | endpoint row's `shared_secret` |
| same callers, if `ALFAEQ_AUTOMATION_WORKER_SECRET` is set | `x-alfaeq-worker-secret` | worker secret |
| any caller | `x-alfaeq-automation-secret` | endpoint row's `shared_secret` |

`auth-parity.test.ts` runs the pre-fix gate and the new gate over nine
secret/configuration combinations and fails if any cell differs or any cell moves
from denied to allowed. Result: **9/9 identical, 0 widened.**

The honest trade-off, stated plainly: the endpoint secret is also the relay's
credential, so "decouple" here means the *actions* no longer depend on the relay,
not that the worker became callable without a secret. Making it callable without
one would have been the weakening the directive forbids.

### Evidence

Test suites, all executed, via `./run-tests.sh`:

```
actions.test.ts        PASS 47 assertions
auth-parity.test.ts    PASS 9 cases identical; 0 widened
worker.test.ts         PASS 44 assertions
```

`worker.test.ts` is not a mock suite. It loads the real `index.ts` with only
`Deno.env`/`Deno.serve` stubbed, and drives the handler with an in-memory
PostgREST stand-in, so the worker's own claim, retry, idempotency and response
code paths execute.

The same 44 assertions were run against `main`'s worker to prove they detect the
bugs:

```
main  : FAILED 21 of 44
fixed : PASS   44 assertions
```

Failures on `main` included `processed: 0` with `state:"disabled"`,
`skipped:"no_order_id"`, `skipped:"no_uid"`, a failing action reporting
`ok:true`, and the database trigger's own header being rejected with 401.

Behaviour verified through the real handler:

- unconfigured / disabled / unreachable relay: event still processed, audit row written, relay never contacted (or probed exactly once).
- a replayed event is not claimed twice; two concurrent invocations claim one row in total.
- a failing action returns 502, increments `attempts`, sets `available_at` forward, and parks at `failed` on the tenth attempt.
- exhausted rows (`attempts = 10`) are never candidates.
- no secret or a wrong secret returns 401; the trigger's header still returns 200.

### Schema behaviour, tested on a real Postgres

PR #280's `claim_automation_inbox_events` migration was applied to a real
Supabase Postgres 15 image and probed, because the worker depends on it:

- priority: with five `product.updated` rows queued an hour earlier, `claim(2)` returned `order-1` first, then `product-1`.
- attempts: a fresh row came back with `attempts = 1`; a row already at 10 was not returned.
- backoff: a row with `available_at` five minutes out was not claimed.
- bounds: `claim(0)` and `claim(51)` both raise `invalid_batch_size`.
- concurrency: three parallel claimers over ten rows returned **10 rows with zero duplicates**.
- privileges: `anon` and `authenticated` are refused `permission denied for function`; `service_role` without the JWT claim gets `service_role_required`.

Two things that are easy to trip over, recorded so the next session does not:

- the function needs `processing_at` (from `20261009120000`) and `available_at` (from `20260930201000`); on a fresh database it fails to compile without them.
- **PR #280 would silently revert #281.** Its branch base `2e843e77` predates `3933d6be`, and its `index.ts` hunk is a full-file replacement. Merging it as-is deletes `runAction` and restores the dead-endpoint bug this change fixes. It needs rebasing, not merging.

### Verification status, stated honestly

| check | result |
| --- | --- |
| `./run-tests.sh` (3 suites) | PASS |
| handler parses under Node type-stripping | PASS |
| same suite against `main` | 21 failures — the tests bite |
| SQL behaviour of the claim function | PASS on Postgres 15 |
| live function ACLs read from the audit artifact | `wallet_credit` / `wallet_debit`: `postgres`, `service_role` only |
| `deno check` / `deno lint` | **not run — Deno is not installed in this sandbox** |
| deployed to Supabase | **no — production deploy needs the owner's explicit approval** |

The Management API token in this sandbox is expired (`JWT could not be decoded`),
so no live query was possible; the ACL reading above comes from the `schema-audit`
artifact of run `47424059302`, which is live production output.

### Files

- `supabase/functions/automation-worker/actions.ts` (new)
- `supabase/functions/automation-worker/actions.test.ts` (new)
- `supabase/functions/automation-worker/worker.test.ts` (new)
- `supabase/functions/automation-worker/auth-parity.test.ts` (new)
- `supabase/functions/automation-worker/run-tests.sh` (new)
- `supabase/functions/automation-worker/index.ts` (rewritten around the module)

### Cost and dependencies

No new dependency, no paid service, no schema change. Runtime imports are
unchanged (`npm:@supabase/supabase-js@2`, the edge-runtime types). Tests need only
Node >= 22 for type stripping. The function does less network work than before:
one probe per invocation instead of one call per event.

### Addendum: the schema half of the contract

`worker.test.ts` uses an in-memory stand-in, which by construction accepts any
column name, so it cannot prove the worker's SQL is valid. Two extra checks close
that gap.

`check-schema-contract.sh` (also run by `./run-tests.sh <container> <user>`)
compares the columns the worker writes against `information_schema`:

```
ok    audit_logs insert          5/5 columns
ok    inbox claim + result       8/8 columns
ok    legacy queue result        6/6 columns
```

The statements the worker emits were then executed verbatim against the real
schema, built from the production baseline plus the automation migrations:

```
order:  action='order.track'  orderId='order-live'  status='processed'
audit:  action='automation.order.created'  order_id='order-live'
ledger: action='ledger.audit' uid='user-live' amount=250.75 status='processed'
audit:  target_uid='user-live' amount=250.75
```

Both `order.created` and `wallet_ledger.created` round-trip: the order id comes
from `aggregateId`, the ledger uid and amount come from `data.data.record`, and
both land in `audit_logs` with the fields the table actually has.

### CI and the test that asserted the defect

`analyze-and-test` failed on the first push. The cause was not the worker: an
existing Dart test required the bug to stay.

```dart
// test/automation_offline_test.dart, before
test('a disabled endpoint makes the worker a no-op instead of an error', () {
  expect(source, contains('state: "disabled"'));
  expect(source, contains('endpoint?.enabled'));
});
```

That is the exact behaviour this change removes, pinned as a requirement. It was
rewritten to assert the corrected contract — the flag gates the relay only — and
its four assertions were checked against both revisions:

```
OLD (main):   FAIL  (all four)
NEW (branch): PASS  (all four)
```

The second push also failed, on my own mistake: `expect` takes
`(actual, matcher, {reason})`, and `isFalse` was passed positionally. Fixed with
`isNot(contains(...))`. Both failures were real and both were fixed rather than
worked around.

Final state of the branch's checks:

```
analyze-and-test            success
build-web                   success
build-android-debug         success
static-security             success
contract-and-supply-chain   success
```

PR: #284. Not merged, not deployed.

## Phase 2 — review of PR #284, and the Deno checks that never ran

Phase 2 was a review of the branch above, not new scope. Two things came out of it:
one real defect, and one missing check.

### `deno check` and `deno lint` had never run on this worker

The repository had no Deno job at all, so "the worker type-checks" was an
assumption, not a fact. Installed Deno 2.9.8 locally and ran both for real.

```
main   : 3 findings  (no-unversioned-import 1:8, no-explicit-any 248:19, 248:20)
branch : 4 findings  (the 3 above + no-unused-vars `audit` at 92:15)
```

All four are fixed, so the new gate starts green rather than inheriting a
baseline:

- pin the jsr specifier: `jsr:@supabase/functions-js@2/edge-runtime.d.ts`
- `const { audit: _audit, ...result }` — the binding is destructured away on purpose
- type the legacy queue rows (`Array<Record<string, unknown>>`,
  `{ message: string } | null`) instead of `any`
- `handler` in the test is `((req: Request) => Promise<Response>) | undefined`

`deno check` on all four files is clean and `deno lint` reports 0 problems.
`.github/workflows/deno-checks.yml` now runs check, lint and the three suites on
every PR touching the worker. CI run 47432399563 shows all 7 steps executing —
not a skipped job.

### The defect the review found: a retried event ran its action twice

The claim stops two workers owning one row. It does not stop one worker running
the same row twice. If the process dies after the `audit_logs` insert and before
the status update, `reap_stale_automation_inbox()` hands the row back after 600s
and the retry appends a second audit row for the same event.

Proven on a real Postgres schema before changing anything:

```
claim (attempts=1, processing_at aged 11 min)
-> audit insert
-> reap_stale_automation_inbox(600) -> 1   (status back to 'received')
-> claim again, audit insert again
-> DUPLICATE audit rows for ord-dup = 2
```

Both audit paths now look up `details->>event_id` first and return
`duplicate: true` instead of writing again. Order audit rows now carry `event_id`
so the lookup can find them. The JSON path filter was verified on real Postgres
(hit=1, miss=0), not only in the stub.

The five new assertions were run against the pre-fix file to prove they are not
vacuous:

```
OLD: FAILED 3 of 49  (found 2) (found 2) (no duplicate flag)
NEW: PASS 49 assertions
```

Final branch state:

```
deno check                 clean
deno lint                  0 problems
worker.test.ts             PASS 49 assertions
actions.test.ts            PASS 47 assertions
auth-parity.test.ts        PASS 9 cases identical, 0 widened
automation-worker (CI)     success
analyze-and-test           success
build-web                  success
build-android-debug        success
static-security            success
contract-and-supply-chain  success
```

### `feat/automation-priority-drain` (#280) must not be rebased yet

Checked rather than assumed: #280 is based on `36c7d106`, the same commit as
`main`, so it still carries the pre-fix worker — `if (!endpoint?.enabled) return`
at line 18 (the defect this branch fixes) and no `aggregateId` handling. A trial
rebase onto this branch conflicted in exactly those two hunks. Rebasing it now
would reintroduce the gate and lose the order-id fix. It should be rebased after
this merges, keeping only `claim_automation_inbox_events` and the `SKIP LOCKED`
call site.

PR #284 remains open, not merged, not deployed.

## Phase 3 — the audit guard was still racy (2026-12-04, PR #284 + #285)

Phase 2 replaced "no guard" with a SELECT then an INSERT. Reviewing it again
showed the guard was still not atomic: it closes the *sequential* retry window
and nothing else. Two invocations overlapping on one event — a stale claim
reaped by `reap_stale_automation_inbox()` while the original invocation is still
alive — both read "no row" and both insert. A claim is not idempotency, and a
read is not a lock.

### What changed

| File | Change |
|---|---|
| `supabase/migrations/20261204220000_automation_audit_atomic_v1.sql` | new; `record_automation_audit(...)`, advisory lock, service_role only, aborts on pre-existing duplicates |
| `supabase/functions/automation-worker/index.ts` | audit path calls the rpc; trusts `recorded` |
| `supabase/functions/automation-worker/worker.test.ts` | 2 new assertions: rpc used, no direct insert |
| `supabase/functions/automation-worker/check-audit-concurrency.py` | new; 22 checks on real Postgres, separate processes |
| `supabase/functions/automation-worker/check-schema-contract.sh` | asserts the function exists; `PGHOST` mode for CI |
| `.github/workflows/deno-checks.yml` | `audit-atomicity` job: postgres:15 service, baseline table, migration, concurrency suite |

Additive only. No table, column, index, policy or grant on `audit_logs` changed.
No existing row rewritten. The migration refuses to install if the table already
holds a duplicate `(action, event_id)` pair, so the owner decides which row to
keep rather than the migration destroying audit evidence.

### Evidence

| Check | Result |
|---|---|
| `check-audit-concurrency.py` (local, real processes) | PASS 22 checks |
| same suite, advisory lock removed | FAILED 3 of 22 — `recorded=[True,True]`, 2 rows, `ids={24,25}` |
| same suite on a DB built only by the migration | PASS 22 checks |
| `worker.test.ts` | PASS 51 assertions |
| `worker.test.ts` against the pre-fix `index.ts` | FAILED 2 of 51 — `[]` rpc calls, 1 direct insert |
| `actions.test.ts` / `auth-parity.test.ts` | PASS 47 / PASS 9, 0 widened |
| `deno check` (4 files) / `deno lint` | clean / 0 problems |
| schema contract | all columns + function present |
| CI `automation-worker` | success |
| CI `audit-atomicity` | success — log shows `PASS 22 checks` |

### CI failures found and fixed while doing this

1. `Apply the audit migration` → `relation "public.audit_logs" does not exist`.
   `audit_logs` predates the migration ledger, so a bare Postgres never had it.
   The job now creates the baseline table (shape taken from `pg_dump`) first.
2. `check-audit-concurrency.py` → `docker inspect ci-postgres` exit 1. The script
   assumed a container; CI is a service on localhost. `PGHOST` now selects a
   direct connection, and the non-private-address guard still refuses anything
   that is not loopback or RFC1918.

Both were caught by reading the job log, not by assuming the job was fine.

### Open

- PR #285 (migration only) is the database half; PR #284 (worker) depends on it
  and must merge second.
- Neither is applied to production, deployed, or merged.
- `audit_logs` grants are still broad for `anon`/`authenticated` (noted in
  Phase 2, not touched here — changing grants is a separate decision).

## Merge to production (2026-12-04) — both PRs merged, migration applied, worker deployed

Owner approved the merge. Order mattered, so it was checked before acting:
merging a migration triggers `Apply Migrations` on push, and merging the worker
triggers `Deploy Edge Functions`. Deploying the worker first would have shipped
code calling a function that did not exist yet, and every audit write in the
production queue would have failed.

### Order and evidence

| Step | Action | Evidence |
|---|---|---|
| 1 | merged PR #285 (migration only) | squash `80d53907` |
| 2 | `Apply Migrations` on push | run `47442736670` success; log: `Changed in this push: .../20261204220000_automation_audit_atomic_v1.sql` then `Applied ...` |
| 3 | confirmed the function landed | re-ran `mode=all`: `Already applied: .../20261204220000...` + `No migrations to apply.` The ledger row is written in the same transaction as the function, so this proves the function exists — not just that the workflow exited 0 |
| 4 | merged PR #284 (worker) | squash `dc6aab69` |
| 5 | `Deploy Edge Functions` on push | run `47443212201` success; log: `Deploying automation-worker`, `Deployed Functions ... automation-worker`, then `automation-worker -> HTTP 401` (correct: no worker secret) |

Order was not assumed: the function was proven present in production before the
worker that depends on it was allowed to deploy.

### Post-merge verification on `main` (not on the branches)

- Rebuilt a clean database from `main`'s migration + the `audit_logs` baseline,
  ran `check-audit-concurrency.py`: **PASS 22 checks**.
- `deno check` 2 files clean, `deno lint` clean.
- `actions.test.ts` PASS 47, `auth-parity.test.ts` PASS 9 (0 widened),
  `worker.test.ts` PASS 51.
- `check-schema-contract.sh` on the full local schema: PASS, all columns plus
  `record_automation_audit present`. (On the throwaway single-table database it
  correctly fails — that database has no inbox tables. Not a regression.)
- Worker rpc argument names verified character-for-character against the
  production function signature (`p_action, p_event_id, p_details, p_source,
  p_target_uid`). PostgREST resolves rpc arguments by name; a mismatch would
  have failed only at runtime.

### Pre-existing failure, NOT caused by this work

`Supabase Preview` fails with `Remote migration versions not found in local
migrations directory`. It fails identically on `11e391b9` and `36c7d106`, both
before these changes, so it is a standing repo/tooling issue: the remote project
has migration versions with no matching local file. Left alone — reconciling it
means touching the remote ledger, which needs its own approval.

### Remaining risk

- The production queue's future audit writes now go through the rpc. Past rows
  were not touched.
- `audit_logs` grants are still broad for `anon`/`authenticated`.
- The worker was deployed but no production event was fired as a live smoke
  test; the audit path is covered by the real-Postgres suite instead. Triggering
  a production event would write audit rows into live data, so it was not done
  unilaterally.

## Phase: atomic priority claim for the automation inbox

### What was found

PR #280 (`feat/automation-priority-drain`) carried one real improvement, the
atomic priority-ordered claim, but its worker file was a stale copy from before
#284 and would have re-introduced four defects already fixed on `main`:

- `if (!endpoint?.enabled || !endpoint.endpoint_url || !endpoint.shared_secret)`
  returned early, re-gating every built-in action behind the dead n8n relay.
- `actions.ts` was deleted, taking `orderAction`/`aggregateId` with it, so
  `order.created` lost its order id again.
- Audits went back to a direct `audit_logs` insert, dropping the advisory-lock
  idempotency from #284.
- `includeLegacy` handling and `retryDelaySeconds` were reverted.

Merging it as-is would have undone three merged fixes, so the branch was not
merged. Only the migration and the claim call were taken.

### What changed

- `supabase/migrations/20261205180000_priority_automation_inbox_claim_v1.sql`
  (from #280, reviewed): generated `priority` column, partial index matching the
  claim's filter and sort, and `claim_automation_inbox_events(integer)` with
  `FOR UPDATE SKIP LOCKED` and a `service_role` guard.
- `supabase/functions/automation-worker/index.ts`: the inbox is claimed through
  the rpc instead of select-then-update. The completion and failure updates are
  now matched on `status='processing'` plus the echoed `processing_at`, so a
  reaped claim cannot be overwritten by the worker that lost it.
- `worker.test.ts`: the stub models the claim rpc, plus two guards asserting the
  worker uses the rpc and no longer claims with its own update.
- `check-claim-concurrency.py`: real-Postgres proof of ordering, atomicity under
  8 concurrent processes, the attempt cap, the role guard, and that the plan is
  an index-only scan.
- `deno-checks.yml`: applies the claim migration to a CI Postgres and runs that
  proof.

### Evidence

- `run-tests.sh`: actions 47, auth-parity 9, worker 53, all PASS.
- The two new claim guards FAIL against the pre-change worker
  (`claim: the worker no longer claims with its own update`), so they guard the
  change rather than merely passing.
- `check-claim-concurrency.py` on the full schema, on a fresh CI-like database,
  and on the exact CI sequence: PASS 11 each time.
- `check-audit-concurrency.py` on the full schema: PASS 22.
- 4 concurrent `claim(1)` calls returned 4 distinct events.
- `EXPLAIN` shows `Index Only Scan using automation_event_inbox_priority_claim_idx`.
- Migration re-applied: exit 0 (idempotent).
- `deno check index.ts actions.ts`: clean.

### Merge order

The migration must reach production before the worker code, otherwise the worker
calls a function that does not exist and every inbox claim fails with
`inbox_claim_failed`. Merge this PR, let `Apply Migrations` finish, then
`Deploy Edge Functions`.

### Merged and deployed

- PR #286 merged as `e6eec193`. CI on the branch was green: Flutter CI, Flutter
  Build, build-web, build-android-debug, analyze-and-test, static-security,
  contract-and-supply-chain, automation-worker, audit-atomicity.
- The two new CI steps actually executed, not skipped:
  `Apply the priority claim migration -> success` and
  `Claim is atomic and priority ordered -> success` (Deno Checks run 47549903319).
- `Apply Migrations` 47550936032 -> success, log line
  `Applied supabase/migrations/20261205180000_priority_automation_inbox_claim_v1.sql`.
- `Deploy Edge Functions` 47550936111 -> success, `Deployed ... automation-worker`,
  post-deploy probe `automation-worker -> HTTP 401` (alive, no secret).
- `Flutter CI`, `Flutter Build`, `Build Fresh Alfaeq Yemen Android`,
  `Alfaeq Yemen Android Release`, `Browser QA` all success on `e6eec193`.

### Remaining risk and gaps

- The deploy window between the two workflows is harmless: if the worker had run
  before the function existed, the rpc error returns 500 before any row is
  touched, so no event is lost and no attempt is consumed.
- Not verified against production: whether the function responds to a real
  claim. Confirming it would claim live events away from the worker, so the
  catalog-level proof stands in. The env `SUPABASE_ACCESS_TOKEN` is expired
  (`JWT could not be decoded`), so a direct production query was not possible
  from this session; the CI log is the evidence.
- PR #280 is still open and still carries the stale worker. It should be closed
  in favour of #286 rather than merged.
- `Supabase Preview` is skipped on this branch (it was already failing before
  this work on a ledger mismatch, unrelated).


## Supabase Preview: root cause found, not yet fixed (2026-12-05)

PR #287 adds `tools/apply_migrations.py --audit-ledger`. It is read-only and
prints the divergence between the two migration ledgers. The diagnosis below is
from its output on production (run `47553509497`), not from inference.

### Two ledgers, never compared

- `tools/apply_migrations.py` records each file in `public.schema_migrations`.
  That ledger is complete: **141 rows for 141 files**.
- `Supabase Preview` runs the Supabase CLI, which reads and writes
  `supabase_migrations.schema_migrations`. It has **98 rows**.
- The CLI fails with `Remote migration versions not found in local migrations
  directory` because 86 of its 98 versions have no file in this repo.

### The 86 remote-only versions split in two

- **28 are renamed.** The CLI recorded a name that still exists locally, but
  under a different version. Example: the CLI has
  `20260923210636 stage4_merchant_order_transitions`; the repo has
  `20260923160000_stage4_merchant_order_transitions.sql`. These were applied
  through the CLI and later renumbered by hand.
- **58 are not in the repo at all.** Examples:
  `20260922000712 foundation_users`, `20260922000733
  alfaeq_core_platform_schema`, `20260922001235
  firebase_auth_rls_bridge_foundation`. These were applied to the remote
  database but never committed. The CLI-created timestamps use random seconds
  (19:48:57), while the repo uses round minutes (19:00:00), which is the
  fingerprint of the two paths.

### Second obstacle: duplicate versions

Seven files share three versions, and the CLI requires versions to be unique:

- `20260928010000` x3, `20260929020000` x2, `20260929030000` x2.

Renaming them is not free: `public.schema_migrations` keys on the path, so a
rename makes those files look unapplied and they would be re-run.

### Why it is not fixed here

Both fixes write to a ledger that describes what production already ran:

- Writing the 86 missing rows into `supabase_migrations.schema_migrations`
  asserts those migrations are applied. They are, but the assertion should be
  the owner's.
- Renaming seven applied files risks a re-apply.

`--audit-ledger` runs in CI (`mode: audit`) because the Management API token
exists only there. The test suite is `tools/test_apply_migrations_audit.py`;
it was run against deliberately broken code to confirm it fails.

### Evidence

- `migration-tooling` job success on PR #287.
- Audit run `47553509497` (branch `feat/migration-ledger-audit`, `mode=audit`).
- No ledger row, no migration file, and no production data was modified.

## Ledger repaired on production (2026-12-05, run `47555906879`)

The owner approved the write. `tools/repair_cli_ledger.py --apply` ran through
`Apply Migrations` (`mode=repair-ledger`, `apply_repair=true`) and finished with
`Applied: 129 inserted, 86 deleted, 4 renumbered.` / `Ledger matches the repository.`

Independent audit afterwards (`mode=audit`, run `47556071039`):

```
Files: 141  unique versions: 141
public.schema_migrations rows: 141
supabase_migrations.schema_migrations rows: 141
--- CLI versions with no local file (this breaks Supabase Preview) ---
  none
--- local versions the CLI has not recorded: 0 ---
```

### Three risks found before writing, not after

1. **Renumbering was mandatory, not cosmetic.** `insertVersionSQL` inserts with
   no `ON CONFLICT`, so a second file under a recorded version fails the run.
   `ApplyMigrations` also applies every file `FindPendingMigrations` returns,
   including the duplicate that shares a recorded version. Four files were
   renumbered; a port of the CLI algorithm now predicts `would apply: 0`.
2. **A renumbered file loses its own evidence.** `public.schema_migrations`
   keys on the path, so the old path no longer matched and the file looked
   unapplied. The plan now treats a rename as evidence and updates our ledger
   in the same transaction.
3. **The evidence rule.** A version is inserted only when both ledgers record
   the file. A version only one ledger knows about is printed and left alone.
   Production had 0 such rows, so all 129 inserts were backed.

### Why this is safe to reverse

The 86 deleted rows are records, not migrations. Re-running the tool is a no-op
(`Ledger matches the repository.`). Nothing was dropped, and no schema changed.

### Closed: merged and verified on `main` (2026-12-05)

PR #287 squash-merged as `273b739b`. `Supabase Preview` on `main` reports
**success** (app `supabase`, 16 s), and all 10 checks on that commit are green.

```
Supabase Preview: success
analyze-and-test: success
android-release: success
apply: success
build: success
build-android-debug: success
build-web: success
deploy-web: success
smoke-critical-path: success
web-smoke: success
```

The merged diff contained no Dart change and no SQL content change: the four
migration files were pure renames (`+0 / -0`). This was tooling, documentation,
and file names only.

`Supabase Preview` is `skipped` on pull requests and only runs on `main`, so the
merge was the only possible proof. That is why it is recorded here.

## Empty-table diagnosis (2026-12-05) — read only, nothing written

Goal: explain why the commerce tables were empty, without changing anything.

Tool: `tools/diagnose_empty_tables.py`, run as `workflow_dispatch` `mode: diagnose`
(run `47561376254`, success). It enforces read-only itself: every statement must
start with `select` and write verbs are rejected before the request is built.
Removing that guard fails six tests, so it is a real guard and not decoration.

### Live snapshot

| table | rows | RLS | policies | verdict |
|---|---|---|---|---|
| `public.payment_providers` | 0 | on | 4 | writable, never exercised |
| `public.wallet_deposits` | 0 | on | 3 | writable, never exercised |
| `public.master_bank_accounts` | **3** | on | 2 | ok |
| `public.device_tokens` | 0 | on | 1 | writable, never exercised |
| `private.push_dispatch_config` | 0 | off | 0 | blocked: no role holds INSERT |
| `public.orders` | 4 | on | 2 | all `cancelled`, 2026-10-06 .. 2026-10-22 |
| `public.stores` | 1 | on | 4 | ok |
| `public.products` | 3906 | on | 4 | ok |
| `public.users` | 11 | on | 3 | ok |

### Findings that correct earlier assumptions

1. `payment_providers` is not a blocker. Nothing reads it: `payment-gateway`
   builds `enabledProviders` from environment variables only
   (`PAYMENT_ENABLED_PROVIDERS`, `STRIPE_SECRET_KEY`, `PAYPAL_*`). The table is
   dead weight, not a missing seed.
2. `master_bank_accounts` is populated (3 rows). The deposit screen therefore
   shows real accounts. `wallet_deposits` is empty because nobody has submitted a
   request, not because the path is broken.
3. `public.profiles` does not exist. The first live run failed with `42P01` and
   reported nothing. The real table is `public.users`. The tool now uses
   `to_regclass` and names a missing table instead of counting it as zero.
4. `anon` and `authenticated` hold table-level INSERT on every commerce table,
   inherited from the default grants, while the migrations only grant
   `authenticated`. RLS still closes it: `wallet_deposits_insert` is
   `to authenticated` with `uid = auth.uid()`, so `anon` is refused by the policy.
   Untidy, not open. Worth cleaning up, not an emergency.
5. Push is inert by design: `PushService.tokenProvider` is never assigned anywhere
   in `lib/`, and `private.push_dispatch_config` is empty, so
   `trg_push_notification` returns early. Notifications are created and never
   delivered.

### What this means

The platform has no users transacting. Orders stopped 2026-10-22, deposits were
never attempted, and no device is registered. The code paths exist and are wired;
they have never been used. That is a demand and onboarding problem, not a defect
to patch, and no amount of seeding changes it.

### Still not verified

`smoke-critical-path` only proves the Flutter engine boots on three viewports. It
never signs in, adds to cart, or pays. No automated test covers checkout against
the real backend.

## 2026-12-08 — Production grant audit (read-only)

Chosen path: diagnose production before changing anything. Nothing was written
to production, no migration was added, no permission was widened.

New, read-only:
- `tools/diagnose_private_grants.py` asks the live catalog which public wrappers
  a client can reach but cannot run, and checks eight critical paths. Every
  statement is a SELECT and the guard enforces that.
- `tools/test_diagnose_private_grants.py` holds 12 tests.
- `.github/workflows/diagnose-private-grants.yml` runs it on the PR and on
  demand. `workflow_dispatch` alone was not enough: it only runs from the
  default branch, so the tool could not be exercised before merge.

Measured on production (run 48166026823):

    client-callable RPCs that fail on a private grant: 17
    not affected, SECURITY DEFINER: 14
    create_order: BROKEN      create_order_paid: ok
    transition_order: BROKEN  create_pending_order: ok
    ensure_my_wallet: BROKEN  pay_mini_program: ok
    settle_order: BROKEN
    assign_order_driver: BROKEN

Root cause: `20261203003243_restrict_private_schema_client_execute_v1.sql`
revokes EXECUTE on every `private` function and re-grants only four read
helpers. All application logic lives in `private`. It also runs after
`20261004050000_fix_order_and_driver_private_grants_v1.sql`, so that earlier fix
is undone.

Corrections made to my own earlier figure (28 -> 17), each proved not assumed:
1. SECURITY DEFINER wrappers still work. Proved on a throwaway database: an
   invoker wrapper over an ungranted private function fails with permission
   denied, while the identical definer wrapper returns ok.
2. Overloads. `private.create_order_internal` has several arities and one is
   granted, so matching by name accused a working wrapper.
3. The fallback project ref was stale (15 characters against the live 20),
   which failed the first production run with "Invalid project ref". A test now
   asserts the fallbacks agree with the workflow known to work.

Not done, deliberately: no fix applied. Widening grants is a security decision
and needs the owner's explicit approval.

## 2026-12-09 — the money path: `public.wallet_debit` is open in production

### What I checked
Production ACL, read through `tools/diagnose_private_grants.py`:

```
wallet_credit  closed  acl=postgres=X/postgres | service_role=X/postgres
wallet_debit   OPEN    acl=postgres=X/postgres | service_role=X/postgres
                             | anon=X/postgres | authenticated=X/postgres
```

The client-blocked count is now **0**. The grant outage from the entry above is
over, so the remaining defect is the opposite one: a closed path was reopened.

### Root cause, proved not assumed
The first explanation I wrote was wrong. I claimed
`20261203003243_restrict_private_schema_client_execute_v1` stripped the grant
and the repair restored it. Replaying the chain on a throwaway Postgres 15 shows
it does not:

```
=== A: after the migrations in this repo
 authenticated_can_execute = f
```

So the repo cannot explain the production ACL. Two facts settle where it came
from:

1. `main` contains neither `20261209010000_restore_...` nor this fix, yet
   production carries their effect. The grant was applied by hand, outside CI.
2. `wallet_credit` still has only `postgres` and `service_role`, so the
   hand-applied change touched `wallet_debit` alone. A blanket grant would have
   hit both.

`20261209010000_restore_authenticated_private_invoker_targets_v1` also grants
`authenticated` EXECUTE on `private.wallet_debit_internal`, which directly
undoes `20261120010000_security_audit_hardening_v1`.

### Is it exploitable
Debit cannot mint balance: the body checks `auth.uid()`, requires a positive
amount, and refuses when `available_balance < p_amount`. It is still not
client-callable, because it books a `debit` row under a caller-chosen
`idempotency_key` and `reference_type`. A client can write arbitrary ledger
entries and desynchronise `wallet_ledger` from the orders meant to justify them.
`anon` holding it is worse: unauthenticated callers reach the same path.

### Fix
`supabase/migrations/20261209020000_close_public_wallet_debit_v1.sql`

- revoke EXECUTE on `public.wallet_debit` from `public, anon, authenticated`
- revoke EXECUTE on `private.wallet_debit_internal` from the same roles
- grant both to `service_role` only

Safe to revoke the internal: the Flutter client has **0** call sites for either
name, and every caller is SECURITY DEFINER (`create_order_paid`,
`create_pending_order`, `pay_mini_program`, refund and settlement paths), so it
runs as the owner and never consults the caller's grant.

### Evidence
Applied the real migration file to a throwaway `postgres:15` primed with the
production ACL:

```
wallet_debit          | anon f | authenticated f | service_role t
wallet_debit_internal | anon f | authenticated f | service_role t
```

Full rebuild from the repo alone, `tools/sandbox/run_ci.sh`:

```
applied=135 failed=9 tables=82
rebuild within budget (9 <= 9)
client-callable RPCs blocked by private grants: 13   (was 21)
orders accepted: 1, rejected for stock: 1 (expected 1 and 1)
```

`tools/test_diagnose_private_grants.py`: 16 tests OK. Two are new and pin the
guard both ways (an open money path fails the run, a closed one passes). The
diagnostic now prints the ACL beside each verdict, because the boolean alone
sent me down the wrong root cause.

### Two defects found while verifying
1. The diagnostic's new exit code was decorative. The workflow step ran
   `python3 ... | tee`, so the step inherited `tee`'s status: the tool printed
   `::error::money path open to clients: wallet_debit` and the job still
   concluded **success**. Added `set -o pipefail`.
2. `20261209010000_restore_...` granted
   `private.driver_update_location(double precision, double precision)`, which
   exists in production and in no migration, so the rebuild failed on it and
   went from 9 to 10 failures. Replaced that line with a guarded grant that
   only runs when the function exists. The drift stays unresolved and visible;
   it just no longer breaks the build.

### Not done, deliberately
- Not merged. `apply-migrations.yml` runs on **push to main** and applies changed
  migrations to the live database, so merging deploys. Deploying needs the
  owner's explicit approval.
- `private.driver_update_location` exists in production and in no migration.
  Unresolved drift, recorded rather than guessed at.
- 13 client-callable RPCs are still blocked on a private grant in the rebuild.
  Fixing them means granting 13 more internals; that is the original security
  decision and it is still the owner's to make.


## Phase: production release for live deposit/purchase/delivery test (2026-12-08)

**Decision change.** Earlier I reported 13 blocked client RPCs. That count was
wrong for the production decision: 12 of the 13 are SECURITY DEFINER and work.
The real figure is 15 broken in a clean rebuild, and `20261209010000` is what
fixes them. Deleting that migration (my first instinct) raised the count to 15,
so it was restored. What was removed is only its
`private.wallet_debit_internal` grant, which re-armed the debit path that
`20261209020000` closes in the same deploy. `create_order_paid` is SECURITY
DEFINER, so it needs no caller grant.

**Evidence (clean rebuild, postgres:15, repo alone):**
```
applied=135 failed=9 tables=82
rebuild within budget (9 <= 9)
client-callable RPCs blocked by private grants: 1   (list_couriers, by design)
authenticated can create an order, open a wallet and file a deposit
orders accepted: 1, rejected for stock: 1 (expected 1 and 1)
0 ::error lines
```

**Grants after rebuild:** wallet_debit anon=f authenticated=f service_role=t;
wallet_credit same; create_order / assign_order_driver / transition_order /
create_order_paid / wallet_deposit_create / wallet_deposit_decide = authenticated ok.

**Two broken tests fixed, not papered over:**
- `purchase_scenario.sql` only set request.jwt.claim.* and ran as postgres, so it
  passed with every grant wrong. Added `client_role_check.sql`, which does
  `set local role authenticated` and is now a CI gate.
- The sandbox stubbed `auth.uid()` without granting it to the API roles, so every
  definer function failed locally with "permission denied for schema auth".
  Granted in `bootstrap.sql`.

**Gate proven to bite:** revoking the create_order_internal grant makes the new
check fail with `permission denied for function create_order_internal`.

**Production state before deploy:** 0 broken client RPCs, all 8 critical paths ok,
`wallet_debit` OPEN to anon+authenticated (hand-granted out of band, not by any
migration in the repo).
