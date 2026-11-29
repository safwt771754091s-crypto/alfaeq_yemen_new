import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  group('Alfaeq Yemen commercial security architecture', () {
    test('merchant portal remains role-gated', () {
      final source = File('lib/screens/merchant_portal_page.dart').readAsStringSync();
      expect(source, contains("import '../services/auth_service.dart';"));
      expect(source, contains("role == 'merchant'"));
      expect(source, contains("role == 'admin'"));
      expect(source, contains("role == 'owner'"));
      expect(source, contains('const MerchantCenterPage()'));
      expect(source, contains('const MerchantOrdersPage()'));
    });

    test('merchant orders use Supabase ownership and server-side transitions', () {
      final orders = File('lib/screens/merchant_orders_page.dart').readAsStringSync();
      final migration = File('supabase/migrations/20260923160000_stage4_merchant_order_transitions.sql').readAsStringSync();
      expect(orders, contains("from('stores').select('id,name,latitude,longitude').eq('owner_id',uid)"));
      expect(orders, contains("rpc('transition_order'"));
      expect(migration, contains('security definer'));
      expect(migration, contains('s.owner_id = uid'));
      expect(migration, contains("raise exception 'not authorized'"));
      expect(migration, contains("raise exception 'invalid merchant order transition'"));
    });

    test('order creation stays on the Supabase transactional RPC', () {
      final orders = File('lib/services/order_service.dart').readAsStringSync();
      final migration = File('supabase/migrations/20260922190300_production_rpc_hardening.sql').readAsStringSync();
      expect(orders, contains("rpc('create_order'"));
      expect(migration, contains('create or replace function public.create_order'));
    });

    test('commercial notifications stay on Supabase', () {
      final page = File('lib/screens/notifications_page.dart').readAsStringSync();
      expect(page, contains("from('notifications')"));
      expect(page, contains("read_at"));
    });

    test('wallet money movement stays server-side and currency-aware', () {
      final qr = File('lib/screens/wallet_qr_page.dart').readAsStringSync();
      // Transfers run in the RPC; the client never edits balances directly.
      expect(qr, contains("rpc('wallet_transfer'"));
      expect(qr, isNot(contains("from('wallets').update")));
      // The transfer currency comes from the user's real wallet, not a literal.
      expect(qr, contains('walletInfo()'));
      expect(qr, isNot(contains("'p_currency': 'YER'")));
    });

    test('wallet checkout is currency-aware and converts USD totals', () {
      final cart = File('lib/screens/cart_page.dart').readAsStringSync();
      // Same-currency debit uses the raw total; otherwise the cart total is
      // converted from the cart currency into the wallet currency.
      expect(cart, contains('_walletCurrency.toUpperCase() == _currency.toUpperCase()'));
      expect(cart, contains('convertBetween(_total.toDouble(), _currency, _walletCurrency)'));
      expect(cart, contains('_walletCovers'));
    });

    test('wallet currency integrity migration guards relabelling and duplicates', () {
      final migration = File('supabase/migrations/20261005120000_wallet_currency_integrity_v1.sql').readAsStringSync();
      expect(migration, contains('create or replace function private.wallet_credit_internal'));
      expect(migration, contains('create or replace function private.wallet_debit_internal'));
      expect(migration, contains('wallet_currency_mismatch'));
      expect(migration, contains('on conflict (uid) do nothing'));
    });


    test('commercial support chat uses server-side RPCs', () {
      final page = File('lib/screens/support_chat_page.dart').readAsStringSync();
      expect(page, contains("rpc('create_support_thread'"));
      expect(page, contains("rpc('send_chat_message'"));
      expect(page, contains("from('chat_messages')"));
    });

    test('commercial app exposes Alfaeq Intelligence only as the user execution assistant', () {
      final home = File('lib/screens/world_home_page.dart').readAsStringSync();
      final ai = File('lib/screens/ai_assistant_page.dart').readAsStringSync();
      expect(home, contains("import 'ai_assistant_page.dart';"));
      expect(home, contains('AiAssistantPage()'));
      expect(ai, contains('AlfaeqAiService'));
      expect(ai, contains('تأكيد التنفيذ'));
    });

    test('product search matches name, description and barcode', () {
      final search = File('lib/services/unified_search_service.dart').readAsStringSync();
      expect(search, contains("metadata->>barcode.ilike"));
      final tools = File('lib/ai/ai_tools.dart').readAsStringSync();
      expect(tools, contains("metadata->>barcode.ilike"));
      expect(tools, contains(".limit(_max)"));
    });

    test('section page search box filters products', () {
      final home = File('lib/screens/world_home_page.dart').readAsStringSync();
      expect(home, contains('class _WorldSectionPageState'));
      expect(home, contains('onChanged: _onQueryChanged'));
      // The catalog projection drops `metadata`, so a barcode query is
      // resolved server-side instead of filtering an in-memory blob.
      expect(home, contains('searchBarcode('),
          reason: 'section filter resolves barcodes server-side');
      expect(home, contains('_productsFuture'));
    });

    test('home offers read published promotions linked to active products', () {
      final home = File('lib/screens/world_home_page.dart').readAsStringSync();
      expect(home, contains('activePromotions'));
      expect(home, contains('_promotionDeals'));
      expect(home, contains("from('products')"));
    });

    test('store and section listings filter server-side instead of truncating', () {
      final store = File('lib/screens/store_detail_page.dart').readAsStringSync();
      // The store page filters by store server-side and pages past the 1000-row
      // PostgREST cap instead of truncating a single page.
      expect(store, contains('activeProductsPaged('));
      expect(store, contains('storeId: widget.store.id'));
      expect(store, isNot(contains('limit: 5000')));
      final program = File('lib/screens/mini_programs_page.dart').readAsStringSync();
      expect(program, contains('activeProductsPaged('));
      expect(program, contains('sectionId: widget.section.id'));
      expect(program, isNot(contains('limit: 5000')));
    });

    test('public update CTA opens its real link', () {
      final home = File('lib/screens/world_home_page.dart').readAsStringSync();
      expect(home, contains("import 'package:url_launcher/url_launcher.dart';"));
      expect(home, contains('launchUrl(uri'));
    });

    test('camera barcode scanner is wired into search', () {
      final scanner = File('lib/screens/barcode_scanner_page.dart').readAsStringSync();
      expect(scanner, contains('MobileScanner('));
      expect(scanner, contains('BarcodeFormat.ean13'));
      final search = File('lib/screens/search_page.dart').readAsStringSync();
      expect(search, contains('BarcodeScannerPage()'));
      expect(search, contains('_scanBarcode'));
    });

    test('home storefront exposes a featured products grid', () {
      final home = File('lib/screens/world_home_page.dart').readAsStringSync();
      expect(home, contains('_FeaturedProductsSection('));
      expect(home, contains('منتجات مختارة لك'));
      // Bounded and filtered server-side: the grid shows 12 cards, so asking
      // for 200 rows downloaded 103 KB per home page visit to discard 188.
      expect(home, contains('inStockOnly: true'));
      expect(home, isNot(contains('activeProducts(limit: 200)')));
    });

    test('account center exposes WeChat-style profile controls', () {
      final home = File('lib/screens/world_home_page.dart').readAsStringSync();
      expect(home, contains("import 'account_center_page.dart';"));
      expect(home, contains('AccountCenterPage()'));

      final page = File('lib/screens/account_center_page.dart').readAsStringSync();
      expect(page, contains('uploadAvatar'));
      expect(page, contains('changePassword'));
      expect(page, contains('changeEmail'));
      expect(page, contains("FileType.image"));
      expect(page, contains('تغيير الصورة'));

      final service = File('lib/services/profile_service.dart').readAsStringSync();
      expect(service, contains("storage.from(_avatarBucket).uploadBinary"));
      expect(service, contains("from('users').upsert"));
      expect(service, contains('signInWithPassword'), reason: 'password change re-authenticates');
    });

    test('password reset uses the built-in mailer first, Resend as fallback', () {
      final auth = File('lib/services/auth_service.dart').readAsStringSync();
      final resetStart = auth.indexOf('sendPasswordReset');
      final resetBody = auth.substring(resetStart, auth.indexOf('Future<AuthResponse> register'));
      expect(resetBody, contains('auth.resetPasswordForEmail'));
      expect(resetBody, contains("'request-password-reset'"));
      expect(
        resetBody.indexOf('auth.resetPasswordForEmail') < resetBody.indexOf("'request-password-reset'"),
        isTrue,
        reason: 'built-in mailer must be attempted before the edge-function fallback',
      );
      final fn = File('supabase/functions/request-password-reset/index.ts').readAsStringSync();
      expect(fn, contains('admin.auth.admin.generateLink'));
      expect(fn, contains('type: "recovery"'));
      expect(fn, contains('api.resend.com/emails'));
      expect(fn, isNot(contains('"detail"')), reason: 'no provider detail leaks to callers');
    });

    test('startup retries the backend connection and offers a reconnect action', () {
      final main = File('lib/main.dart').readAsStringSync();
      expect(main, contains('for (var attempt = 0; attempt < 3; attempt++)'));
      expect(main, contains('إعادة المحاولة'));
      expect(main, contains('تعذر الاتصال بخادم الفائق يمن'));
      final login = File('lib/screens/login_page.dart').readAsStringSync();
      expect(login, contains("error.contains('Unable to connect')"));
      expect(login, contains("error.contains('ClientException')"));
    });

    test('admin overview derives presence without the missing users.is_online column', () {
      final admin = File('lib/screens/admin_dashboard.dart').readAsStringSync();
      expect(
        admin,
        isNot(contains("from('users').select('uid').eq('is_online'")),
        reason: 'public.users has no is_online column; the query used to 400 and blank the whole overview',
      );
      expect(admin, contains("from('login_events').select('uid,login_at')"));
      expect(admin, contains('hours: 24'));
    });

    test('catalog importer never probes the optional platform-api function on startup', () {
      final importer = File('lib/services/super_alfaeq_catalog_importer.dart').readAsStringSync();
      // The products table is authoritative; the edge function is only a
      // fallback when the table is empty, so a missing deployment cannot spam
      // the console with CORS errors during login.
      final readyBody = importer.substring(importer.indexOf('Future<bool> isReady'), importer.indexOf('Future<int> importIfNeeded'));
      expect(readyBody, contains("from('products')"));
      expect(readyBody, isNot(contains("'platform-api'")), reason: 'readiness must not hit the edge function first');
      expect(importer, contains('_remoteReady'));
    });

    test('wallet recharge vouchers are issued and redeemed through staff-gated RPCs', () {
      final migration = File('supabase/migrations/20261005180000_wallet_topup_vouchers_v1.sql').readAsStringSync();
      expect(migration, contains('create or replace function public.issue_wallet_vouchers'));
      expect(migration, contains('create or replace function public.redeem_wallet_voucher'));
      expect(migration, contains('private.is_platform_staff()'));
      expect(migration, contains('grant execute on function public.issue_wallet_vouchers'));
      final page = File('lib/screens/wallet_vouchers_page.dart').readAsStringSync();
      expect(page, contains("rpc('issue_wallet_vouchers'"));
      expect(page, contains("rpc('list_wallet_vouchers'"));
      final qr = File('lib/screens/wallet_qr_page.dart').readAsStringSync();
      expect(qr, contains("rpc('redeem_wallet_voucher'"));
    });

    test('edge functions invoked from the web client answer CORS preflight', () {
      // Every function the Flutter web bundle calls must handle OPTIONS,
      // otherwise the browser blocks the request before it reaches the handler.
      const browserInvoked = [
        'ai-gateway',
        'automation-event-gateway',
        'create-merchant-invite',
        'developer-control',
        'request-password-reset',
      ];
      for (final name in browserInvoked) {
        final source = File('supabase/functions/$name/index.ts').readAsStringSync();
        expect(source, contains('Access-Control-Allow-Origin'), reason: '$name must send CORS headers');
        expect(source, contains('OPTIONS'), reason: '$name must answer the preflight');
      }
    });

    test('ai-gateway falls back to free providers when the primary is exhausted', () {
      // The Gemini free tier returns 429 under load. The gateway must keep the
      // assistant answering by trying a key-free OpenAI-compatible provider
      // instead of surfacing a raw provider error to the app.
      final fn = File('supabase/functions/ai-gateway/index.ts').readAsStringSync();
      expect(fn, contains('normalizeChatUrl'));
      expect(fn, contains('callProviders'));
      expect(fn, contains('FREE_FALLBACKS'));
      expect(fn, contains('https://text.pollinations.ai/openai'));
      expect(fn, contains('AI_ENABLE_FREE_FALLBACK'));
      // A dead model (404) or any non-2xx from one provider must advance the
      // chain instead of being returned as-is to the app.
      expect(fn, contains('result.status >= 200 && result.status < 300'));
      expect(fn, contains('ai_provider_unavailable'));
      expect(fn, isNot(contains('/v1/v1/chat/completions')));
    });

    test('a free provider quota notice is not shown to the user as an answer', () {
      // A free upstream can answer 200 OK with a body that is really a quota
      // notice (Pollinations: "API key ... reached its budget"). That must be
      // detected and treated as a provider failure so the app never renders it.
      final fn = File('supabase/functions/ai-gateway/index.ts').readAsStringSync();
      expect(fn, contains('detectProviderNotice'));
      expect(fn, contains('ai_provider_notice'));
      expect(fn, contains('isProviderNotice'));
      final service = File('lib/services/unsloth_ai_service.dart').readAsStringSync();
      expect(service, contains("case 'ai_provider_notice'"),
          reason: 'the app must translate the notice error into Arabic guidance');
    });

    test('a misconfigured provider URL is skipped instead of retried', () {
      // A secret holding a random hex value (not a URL) used to cost three
      // retries per request before the chain fell through. Providers whose
      // chat URL is not a valid http(s) URL must be dropped up front.
      final fn = File('supabase/functions/ai-gateway/index.ts').readAsStringSync();
      expect(fn, contains('isValidHttpUrl'));
      expect(fn, contains('usableProviders'));
      expect(fn, contains('callProviders(usableProviders'));
    });

    test('a transient 429 retries the chain instead of failing the request', () {
      // A free provider's rolling per-minute limit used to fail the whole
      // request as soon as it 429'd once. The chain must retry the provider and
      // sweep the whole list again before surfacing an error.
      final fn = File('supabase/functions/ai-gateway/index.ts').readAsStringSync();
      expect(fn, contains('CHAIN_ATTEMPTS'));
      expect(fn, contains('PROVIDER_ATTEMPTS'));
      expect(fn, contains('sawTransient'));
    });

    test('an empty provider reply is not returned as a blank answer', () {
      // Some free providers answer 200 with no content and no tool calls; the
      // app renders only `content`, so a blank reply must be treated as a
      // provider failure and the chain must keep trying.
      final fn = File('supabase/functions/ai-gateway/index.ts').readAsStringSync();
      expect(fn, contains('detectEmptyCompletion'));
      expect(fn, contains('ai_provider_empty'));
      final service = File('lib/services/unsloth_ai_service.dart').readAsStringSync();
      expect(service, contains("case 'ai_provider_empty'"),
          reason: 'the app must translate an empty reply into Arabic guidance');
    });

    test('catalog pages past the PostgREST 1000-row cap', () {
      // Supabase/PostgREST caps every response at 1000 rows regardless of the
      // requested limit, so the UI must page through the catalog or it silently
      // shows only the first 1000 of 3892 products.
      final catalog = File('lib/services/catalog_service.dart').readAsStringSync();
      expect(catalog, contains('activeProductsPaged'));
      expect(catalog, contains('CountOption.exact'));
      expect(catalog, contains('.range('));
      expect(catalog, contains('maxRowsPerRequest = 1000'));

      for (final page in [
        'lib/screens/products_page.dart',
        'lib/screens/store_detail_page.dart',
        'lib/screens/mini_programs_page.dart',
        'lib/screens/world_home_page.dart',
      ]) {
        final src = File(page).readAsStringSync();
        expect(src, isNot(contains('limit: 5000')), reason: '$page must page instead of a 5000 limit');
      }
      expect(File('lib/screens/products_page.dart').readAsStringSync(), contains('activeProductsPaged'));
      expect(File('lib/screens/store_detail_page.dart').readAsStringSync(), contains('activeProductsPaged'));
      expect(File('lib/screens/mini_programs_page.dart').readAsStringSync(), contains('activeProductsPaged'));
    });

    test('customer shell mirrors the WeChat tab layout with a Discover hub', () {
      // WeChat's primary tabs are Chats, Contacts, Discover, Me. The Alfaeq
      // shell keeps that shape (Home, Chats, Contacts, Discover, Account) with
      // every other super-app surface reachable from Discover.
      final home = File('lib/screens/world_home_page.dart').readAsStringSync();
      expect(home, contains("'الرئيسية'"));
      expect(home, contains("'المحادثات'"));
      expect(home, contains("'الجهات'"));
      expect(home, contains("'اكتشف'"));
      expect(home, contains("'حسابي'"));
      expect(home, contains('class DiscoverPage'));
      expect(home, contains('const DiscoverPage()'));
      expect(home, contains('const ConversationsPage()'));
      expect(home, contains('const ContactsPage()'));
      expect(home, contains('const AccountCenterPage()'));
      // Discover must expose the WeChat-style entries.
      expect(home, contains('MiniProgramsPage()'));
      expect(home, contains('MomentsPage()'));
      expect(home, contains('ReelsPage()'));
      expect(home, contains('LiveLobbyPage()'));
      expect(home, contains('ServicesHubPage()'));
    });

    test('live rooms (البث المباشر) mirror the Reels architecture', () {
      final page = File('lib/screens/live_rooms_page.dart').readAsStringSync();
      expect(page, contains('class LiveLobbyPage'));
      expect(page, contains('class LiveRoomPage'));
      expect(page, contains('VideoPlayerController'));

      final service = File('lib/services/live_service.dart').readAsStringSync();
      expect(service, contains("rpc('live_rooms_feed'"));
      expect(service, contains("rpc('live_messages_list'"));
      expect(service, contains("rpc('live_start_room'"));
      expect(service, contains("rpc('live_end_room'"));
      expect(service, contains("from('live_messages')"));

      final migration = File('supabase/migrations/20261025020000_live_rooms_v1.sql').readAsStringSync();
      expect(migration, contains('create table if not exists public.live_rooms'));
      expect(migration, contains('function public.live_rooms_feed'));
      expect(migration, contains('function public.live_start_room'));
      expect(migration, contains('function public.live_end_room'));
    });

    test('reels (فيديو الفائق) mirrors the Moments architecture', () {
      final page = File('lib/screens/reels_page.dart').readAsStringSync();
      expect(page, contains('class ReelsPage'));
      expect(page, contains('class ReelsComposerPage'));
      expect(page, contains("_service.registerView("));
      expect(page, contains('VideoPlayerController'));

      final service = File('lib/services/reels_service.dart').readAsStringSync();
      expect(service, contains("rpc('reels_feed'"));
      expect(service, contains("rpc('reel_comments_list'"));
      expect(service, contains("rpc('notify_reel_comment'"));
      expect(service, contains("from('reel_likes')"));

      final migration = File('supabase/migrations/20261025010000_reels_v1.sql').readAsStringSync();
      expect(migration, contains('create table if not exists public.reels'));
      expect(migration, contains('function public.reels_feed'));
      expect(migration, contains('function public.reel_register_view'));
      expect(migration, contains("'reels'"));
    });

    test('moments support inline video alongside photos', () {
      final page = File('lib/screens/moments_page.dart').readAsStringSync();
      expect(page, contains('class _MomentVideo'));
      expect(page, contains('VideoPlayerController.networkUrl'));
      expect(page, contains('_pickVideos'));
      expect(page, contains('video_urls'));

      final service = File('lib/services/moments_service.dart').readAsStringSync();
      expect(service, contains('uploadVideo'));
      expect(service, contains("'video_urls': videoUrls"));

      final migration = File('supabase/migrations/20261028050000_moments_video_v1.sql').readAsStringSync();
      expect(migration, contains('add column if not exists video_urls text[]'));
      expect(migration, contains('function public.moments_feed'));
      expect(migration, contains('video_urls text[]'));
      expect(migration, contains("'video/mp4'"));
      // A video-only moment must satisfy the body-or-media guard.
      expect(migration, contains('moments_body_or_media'));
      expect(migration, contains('array_length(video_urls, 1) is not null'));
    });

    test('contacts directory mirrors WeChat Contacts', () {
      final page = File('lib/screens/contacts_page.dart').readAsStringSync();
      expect(page, contains('class ContactsPage'));
      expect(page, contains('class DirectChatPage'));
      expect(page, contains("rpc('start_direct_thread'"));
      expect(page, contains("_rpcList('my_saved_contacts')"));
      expect(page, contains("_rpcList('list_my_contacts')"));
      expect(page, contains("from('user_contacts')"));
      final migration = File('supabase/migrations/20261006010000_wechat_contacts_v1.sql').readAsStringSync();
      expect(migration, contains('create table if not exists public.user_contacts'));
      expect(migration, contains('function public.start_direct_thread'));
      expect(migration, contains('function public.my_saved_contacts'));
    });

    test('realtime publication covers every table the app streams', () {
      // A `.stream()` call on a table missing from supabase_realtime never
      // delivers rows (the admin login log showed "تعذر قراءة سجل الدخول").
      final migration = File('supabase/migrations/20261005210000_realtime_publication_parity_v1.sql').readAsStringSync();
      for (final table in ['login_events', 'products', 'stores']) {
        expect(migration, contains(table), reason: '$table must be added to the publication');
      }
      expect(migration, contains('supabase_realtime'));
      final dashboard = File('lib/screens/admin_dashboard.dart').readAsStringSync();
      expect(dashboard, contains("from('login_events').stream("));
    });

    test('merchant invites carry a store section so approved stores are visible', () {
      // Stores created from an invite had section_id NULL, so
      // CatalogService.approvedStores(sectionId) never listed them.
      final migration = File('supabase/migrations/20261005220000_merchant_store_sections_v1.sql').readAsStringSync();
      expect(migration, contains('add column if not exists section_id'));
      expect(migration, contains("v_section := 'markets'"));
      final inviteFn = File('supabase/functions/create-merchant-invite/index.ts').readAsStringSync();
      expect(inviteFn, contains('section_id: section || "markets"'));
      final page = File('lib/screens/merchant_invites_page.dart').readAsStringSync();
      expect(page, contains("'section': _section"));
    });

    test('customer stores tab lists every approved store, not only sections', () {
      final catalog = File('lib/services/catalog_service.dart').readAsStringSync();
      expect(catalog, contains('allApprovedStores'));
      expect(catalog, contains("inFilter('status', ['approved', 'active'])"));
      final home = File('lib/screens/world_home_page.dart').readAsStringSync();
      expect(home, contains('CatalogService().allApprovedStores('));
      expect(home, contains('كل المتاجر المعتمدة'));
    });

    test('online payment layer never lets a client mark an order paid', () {
      final migration = File('supabase/migrations/20261005230000_payment_gateway_v1.sql').readAsStringSync();
      // money-moving RPCs are service-role only
      expect(migration, contains('revoke all on function public.mark_order_paid'));
      expect(migration, contains('from public, anon, authenticated'));
      expect(migration, contains('revoke all on function public.attach_payment_provider'));
      expect(migration, contains('create or replace function public.create_pending_order'));
      // the client-facing pending-order RPC is granted to authenticated only
      expect(migration, contains('grant execute on function public.create_pending_order'));
    });

    test('payment-gateway edge function handles CORS and verifies the Stripe webhook', () {
      final fn = File('supabase/functions/payment-gateway/index.ts').readAsStringSync();
      expect(fn, contains('if (req.method === "OPTIONS") return new Response("ok"'));
      expect(fn, contains('verifyStripeSignature'));
      expect(fn, contains('mark_order_paid'));
      final config = File('supabase/config.toml').readAsStringSync();
      expect(config, contains('[functions.payment-gateway]'));
    });

    test('checkout exposes configured online providers', () {
      final order = File('lib/services/order_service.dart').readAsStringSync();
      expect(order, contains('createPendingOrder'));
      expect(order, contains('paymentProviders'));
      final cart = File('lib/screens/cart_page.dart').readAsStringSync();
      expect(cart, contains('online_'));
      expect(cart, contains('_paymentProviders'));
    });

    test('chat realtime notifies members and tracks unread', () {
      final migration = File('supabase/migrations/20261005240000_chat_realtime_unread_v1.sql').readAsStringSync();
      expect(migration, contains('create trigger chat_message_notify'));
      expect(migration, contains("perform private.notify_user("));
      expect(migration, contains('create or replace function public.mark_thread_read'));
      expect(migration, contains('create or replace function public.my_thread_unread_counts'));
      expect(migration, contains("grant execute on function public.mark_thread_read(uuid) to authenticated"));
      final page = File('lib/screens/conversations_page.dart').readAsStringSync();
      expect(page, contains("rpc('my_thread_unread_counts')"));
      expect(page, contains("rpc('mark_thread_read'"));
    });

    test('push notification infrastructure is provider-ready', () {
      final migration = File('supabase/migrations/20261005250000_push_notifications_v1.sql').readAsStringSync();
      expect(migration, contains('create table if not exists public.device_tokens'));
      expect(migration, contains('create or replace function public.register_device_token'));
      expect(migration, contains('create trigger push_on_notification'));
      expect(migration, contains('net.http_post'));
      expect(File('supabase/functions/push-dispatch/index.ts').existsSync(), isTrue);
      final config = File('supabase/config.toml').readAsStringSync();
      expect(config, contains('[functions.push-dispatch]'));
      final service = File('lib/services/push_service.dart').readAsStringSync();
      expect(service, contains('register_device_token'));
    });

    test('local transfer payment flow is wired', () {
      final migration = File('supabase/migrations/20261005260000_local_transfer_payment_v1.sql').readAsStringSync();
      expect(migration, contains('create or replace function public.submit_local_payment'));
      expect(migration, contains('create or replace function public.approve_local_payment'));
      expect(migration, contains("grant execute on function public.submit_local_payment(text, text, text, text) to authenticated"));
      expect(migration, contains('private.is_platform_staff()'));
      final gateway = File('supabase/functions/payment-gateway/index.ts').readAsStringSync();
      expect(gateway, contains('local_transfer'));
      final cart = File('lib/screens/cart_page.dart').readAsStringSync();
      expect(cart, contains('_submitLocalTransfer'));
      expect(cart, contains("'local_transfer'"));
      final service = File('lib/services/order_service.dart').readAsStringSync();
      expect(service, contains('submitLocalPayment'));
      expect(service, contains('approveLocalPayment'));
    });

    test('fx rates are correct and staff-editable', () {
      final migration = File('supabase/migrations/20261005270000_fix_fx_rates_sar_v1.sql').readAsStringSync();
      // The USD base rate must stay 1 and SAR must be the riyal peg, not 410.
      expect(migration, contains("'SAR', 3.75"));
      expect(migration, contains("(value->'rates'->>'SAR') = '410'"));
      expect(migration, contains('usd_rate_must_be_one'));
      expect(migration, contains('rates_must_be_positive'));
      final service = File('lib/services/currency_service.dart').readAsStringSync();
      expect(service, contains('Future<void> updateRates'));
      expect(service, contains("rpc('set_fx_rates'"));
      expect(File('lib/screens/fx_rates_page.dart').existsSync(), isTrue);
      final dashboard = File('lib/screens/admin_dashboard.dart').readAsStringSync();
      expect(dashboard, contains('FxRatesPage'));
    });

    test('delivery lifecycle settles driver load and guards transitions', () {
      final migration = File('supabase/migrations/20261005280000_delivery_lifecycle_integrity_v1.sql').readAsStringSync();
      expect(migration, contains('create or replace function private.driver_update_order'));
      expect(migration, contains("active_order_count = greatest(0, active_order_count - 1)"));
      expect(migration, contains('perform public.release_order_inventory(p_order_id)'));
      expect(migration, contains('cannot_cancel_paid_order'));
      expect(migration, contains("'invalid customer transition'"));
      expect(migration, contains('create or replace function private.transition_order_internal'));
    });

    test('customers can cancel unpaid orders from the app', () {
      final service = File('lib/services/order_service.dart').readAsStringSync();
      expect(service, contains('Future<void> cancelMyOrder'));
      expect(service, contains("rpc('transition_order'"));
      final page = File('lib/screens/my_orders_page.dart').readAsStringSync();
      expect(page, contains('canCancel'));
      expect(page, contains('_cancel('));
      expect(page, contains('cannot_cancel_paid_order'));
    });

    test('merchant settlement converts order currency into the wallet currency', () {
      final migration = File('supabase/migrations/20261005290000_settlement_currency_integrity_v1.sql').readAsStringSync();
      expect(migration, contains('create or replace function private.fx_convert'));
      expect(migration, contains('create or replace function private.settle_order_to_merchant'));
      expect(migration, contains('private.fx_convert(v_entry.amount, v_order_currency, v_wallet.currency)'));
      expect(migration, contains("'order_amount', v_entry.amount"));
      expect(migration, contains("'wallet_currency', v_wallet.currency"));
    });

    test('customers can view the order invoice', () {
      final page = File('lib/screens/delivery_tracking.dart').readAsStringSync();
      expect(page, contains("rpc('get_order_invoice'"));
      expect(page, contains('_showInvoice'));
      expect(page, contains('فاتورة الطلب'));
    });

    test('catalog currency correction converts SAR-sourced prices to SAR', () {
      final migration = File('supabase/migrations/20261005300000_catalog_currency_correction_v1.sql').readAsStringSync();
      // Imported catalog rows were labelled USD but hold SAR prices: convert once.
      expect(migration, contains("currency = 'SAR'"));
      expect(migration, contains("price_currency_corrected"));
      // Order pricing converts from the product currency, not a hardcoded USD.
      expect(migration, contains('private.fx_convert(v_product.price, v_item_currency, v_disp)'));
      expect(migration, contains('private.fx_convert(v_total, coalesce(v_currency'));
      expect(migration, contains('private.fx_convert(v_total, v_curr, v_wallet_curr)'));
    });

    test('the 3.75x catalog over-correction is reversed once', () {
      // The earlier migration multiplied the already-SAR source prices by 3.75,
      // inflating the whole supermarket catalog. The fix divides back once.
      final fix = File('supabase/migrations/20261007020000_catalog_price_overcorrection_fix_v1.sql').readAsStringSync();
      expect(fix, contains('price / coalesce((public.get_fx_rates()'));
      expect(fix, contains("'price_overcorrection_fixed'"));
      expect(fix, contains("(metadata ->> 'price_overcorrection_fixed')::boolean, false) = false"));
    });

    test('product authoring forms persist the chosen price currency', () {
      final merchant = File('lib/screens/merchant_center_page.dart').readAsStringSync();
      final edit = File('lib/screens/product_edit_page.dart').readAsStringSync();
      final bulk = File('lib/screens/bulk_product_import_page.dart').readAsStringSync();
      // No authoring surface may silently label a price as USD.
      expect(merchant, isNot(contains("'currency': 'USD'")));
      expect(bulk, isNot(contains("'currency': 'USD'")));
      expect(merchant, contains("'currency': _priceCurrency"));
      expect(edit, contains("'currency': _currency"));
      expect(bulk, contains("'currency': _priceCurrency"));
    });

    test('admin quick data entry stores YER for its YER-labelled price', () {
      final entry = File('lib/screens/admin_data_entry.dart').readAsStringSync();
      expect(entry, contains('السعر الحقيقي بالريال اليمني'));
      expect(entry, contains("'currency': 'YER'"));
      expect(entry, isNot(contains("'currency': 'USD'")));
    });

    test('a cart cannot mix currencies and fail at checkout', () {
      final catalog = File('lib/services/catalog_service.dart').readAsStringSync();
      // The server rejects mixed-currency orders; block it when adding instead.
      expect(catalog, contains('cartCurrency != productCurrency'));
      expect(catalog, contains('لا يمكن خلط أصناف بعملات مختلفة'));
    });

    test('profile wallet balance is converted from the wallet currency', () {
      final profile = File('lib/services/profile_service.dart').readAsStringSync();
      final account = File('lib/screens/account_center_page.dart').readAsStringSync();
      expect(profile, contains('available_balance,currency'));
      expect(profile, contains("'currency': currency"));
      expect(account, contains('convertBetween((_stats['));
    });

    test('checkout records orders in the user display currency', () {
      final cart = File('lib/screens/cart_page.dart').readAsStringSync();
      // All three checkout paths must forward the chosen display currency, or
      // the server silently stores the order in the default (YER).
      expect('displayCurrency: _displayCurrency'.allMatches(cart).length, 3);
    });

    test('the AI cart and order tools honor currency rules', () {
      final tools = File('lib/ai/ai_tools.dart').readAsStringSync();
      expect(tools, contains('لا يمكن خلط أصناف بعملات مختلفة'));
      expect(tools, contains("'p_display_currency':CurrencyService.instance.displayCurrency"));
    });

    test('restaurants are a distinct section from groceries/markets', () {
      final sections = File('lib/core/app_sections.dart').readAsStringSync();
      // The two must not be merged into one label any more.
      expect(sections, isNot(contains('المطاعم والبقالات')));
      expect(sections, contains("AppSection('restaurants', 'المطاعم'"));
      expect(sections, contains("AppSection('markets', 'المتاجر والبقالات'"));
      final migration = File('supabase/migrations/20261007010000_separate_restaurants_and_markets_v1.sql').readAsStringSync();
      expect(migration, contains("set section_id = 'markets'"));
      expect(migration, contains("title = 'المطاعم'"));
    });

    test('product lists reflect live stock after a purchase', () {
      // A purchase decrements products.stock_base; the lists must observe the
      // change. A realtime stream would truncate at 1000 rows, so the pages
      // page through the catalog and re-page on product change events.
      final store = File('lib/screens/store_detail_page.dart').readAsStringSync();
      final all = File('lib/screens/products_page.dart').readAsStringSync();
      final home = File('lib/main.dart').readAsStringSync();
      for (final src in [store, all]) {
        expect(src, contains('activeProductsPaged('));
        expect(src, contains('onPostgresChanges('));
        expect(src, contains('ProductUnit.stockBase(p)'));
      }
      // The home store card still streams a small preview.
      expect(home, contains(".stream(primaryKey: ['id'])"));
      expect(home, contains('ProductUnit.stockBase(p)'));
      // Out-of-stock products cannot be added.
      expect(store, contains('stockBase > 0 ? onAdd : null'));
      expect(all, contains('stockBase > 0 ? onAdd : null'));
    });

    test('weighted cart quantities forward quantity_base to the order RPC', () {
      final orders = File('lib/services/order_service.dart').readAsStringSync();
      // Without quantity_base the server would reserve sale-unit counts, so a
      // 2 kg line would only hold 2 g against stock.
      expect(orders, contains("'quantity_base': item['quantityBase'] ?? item['quantity_base']"));
    });

    test('assigning a courier moves the order into the delivery pipeline', () {
      final migration = File('supabase/migrations/20261008010000_courier_assignment_and_product_reference_v1.sql').readAsStringSync();
      // assign_order_driver must flip delivery_status or the courier app never
      // shows action buttons for the order.
      expect(migration, contains('delivery_status = case'));
      expect(migration, contains("else 'assigned'"));
      // Couriers may self-accept; staff may assign to anyone.
      expect(migration, contains("auth.uid()::text is distinct from p_driver_id"));
      expect(migration, contains("raise exception 'staff_required'"));
    });

    test('couriers can be listed and approved by platform staff', () {
      final migration = File('supabase/migrations/20261008010000_courier_assignment_and_product_reference_v1.sql').readAsStringSync();
      expect(migration, contains('create or replace function private.list_couriers'));
      expect(migration, contains('create or replace function private.approve_courier'));
      expect(migration, contains('create or replace function public.approve_courier'));
      final service = File('lib/services/dispatch_service.dart').readAsStringSync();
      expect(service, contains("rpc('approve_courier'"));
      expect(service, contains('couriersStream'));
      // Dispatch queue must include freshly-created orders too.
      expect(service, contains("inFilter('delivery_status',['pending','awaiting_assignment'])"));
    });

    test('the courier fleet map reads the drivers table correctly', () {
      final page = File('lib/screens/driver_fleet_map_page.dart').readAsStringSync();
      // PK is uid, not id, and coordinates live in current_location.
      expect(page, contains(".from('drivers').stream(primaryKey: ['uid'])"));
      expect(page, contains("data['current_location']"));
      expect(page, contains("data['uid']"));
    });

    test('bulk product import persists a reference column', () {
      final migration = File('supabase/migrations/20261008010000_courier_assignment_and_product_reference_v1.sql').readAsStringSync();
      expect(migration, contains('alter table public.products add column if not exists reference text'));
      expect(migration, contains('products_store_reference_uidx'));
    });

    test('android release builds sign with a keystore supplied via CI secrets', () {
      final script = File('tools/configure_android_signing.py').readAsStringSync();
      expect(script, contains('ANDROID_KEYSTORE_BASE64'));
      // Passwords must come from the environment, never be written to source.
      expect(script, contains('System.getenv("ALFAEQ_STORE_PASSWORD")'));
      expect(script, isNot(contains('storePassword = "')));
      expect(script, contains('using debug signing'));
      final workflow = File('.github/workflows/android-release.yml').readAsStringSync();
      expect(workflow, contains('tools/configure_android_signing.py'));
      expect(workflow, contains('secrets.ANDROID_KEYSTORE_BASE64'));
      expect(workflow, contains('ALFAEQ_STORE_PASSWORD'));
    });

    test('keystores and key.properties can never be committed', () {
      final ignore = File('.gitignore').readAsStringSync();
      expect(ignore, contains('android/key.properties'));
      expect(ignore, contains('*.keystore'));
      expect(ignore, contains('*.jks'));
      expect(File('tools/android_keystore.sh').existsSync(), isTrue);
    });

    test('cancelling an order also settles its delivery status', () {
      final migration = File('supabase/migrations/20261010010000_cancel_clears_delivery_status_v1.sql').readAsStringSync();
      expect(migration, contains("p_delivery_status := 'cancelled'"));
      expect(migration, contains('orders_settle_delivery_on_cancel'));
      expect(migration, contains("set delivery_status = 'cancelled'"));
    });

    test('courier queues never offer cancelled orders', () {
      for (final path in const [
        'lib/services/dispatch_service.dart',
        'lib/screens/driver_center_page.dart',
        'lib/screens/smart_dispatch_page.dart',
      ]) {
        final source = File(path).readAsStringSync();
        expect(source, contains("neq('status','cancelled')"),
            reason: '$path must exclude cancelled orders from the courier queue');
      }
    });

    test('the app version tracks the published release', () {
      final pubspec = File('pubspec.yaml').readAsStringSync();
      final match = RegExp(r'^version:\s*(\d+)\.(\d+)\.(\d+)\+(\d+)\s*$', multiLine: true).firstMatch(pubspec);
      expect(match, isNotNull, reason: 'pubspec.yaml must declare version: x.y.z+build');
      expect(int.parse(match!.group(4)!), greaterThanOrEqualTo(5));
    });

    test('the WhatsApp console can provision the Meta webhook from the app', () {
      final page = File('lib/screens/whatsapp_automation_page.dart').readAsStringSync();
      expect(page, contains("rpc('set_whatsapp_config'"),
          reason: 'staff must be able to save the Meta credentials from the app');
      expect(page, contains('/functions/v1/whatsapp-webhook'),
          reason: 'the console must show the webhook URL to paste into Meta');
      // Credentials must be entered by the user, never hardcoded.
      expect(page, isNot(contains('EAA')));
    });

    test('the web app can open without internet after the first visit', () {
      final sw = File('store/site/flutter_service_worker.js');
      final manifest = File('store/site/manifest.json');
      final index = File('web/index.html').readAsStringSync();
      final workflow = File('.github/workflows/flutter_build.yml').readAsStringSync();

      expect(sw.existsSync(), isTrue, reason: 'an offline service worker must ship with the web app');
      expect(manifest.existsSync(), isTrue, reason: 'a PWA manifest is required to install the app on a phone');
      final swSource = sw.readAsStringSync();
      expect(swSource, contains('addEventListener(\'fetch\''));
      expect(swSource, contains('main.dart.js'),
          reason: 'the engine bundle must be precached or offline start fails');
      expect(index, contains('manifest.json'));
      expect(index, contains("serviceWorker.register"));
      // The build must copy our offline worker over the generated one.
      expect(workflow, contains('cp -f store/site/flutter_service_worker.js build/web/flutter_service_worker.js'));
      expect(workflow, contains('App does not open without internet'),
          reason: 'CI must fail when the offline path breaks');
    });

    test('chat money transfer stays server-side and posts a structured bubble', () {
      final service = File('lib/services/chat_transfer_service.dart').readAsStringSync();
      final migration = File('supabase/migrations/20261028020000_chat_p2p_transfer_v1.sql').readAsStringSync();
      // The client only calls RPCs and never edits balances.
      expect(service, contains("rpc('chat_transfer_send'"));
      expect(service, contains("rpc('direct_thread_peer'"));
      expect(service, isNot(contains("from('wallets').update")));
      // The wrapper delegates to the single audited wallet mutation.
      expect(migration, contains('function public.chat_transfer_send'));
      expect(migration, contains('public.wallet_transfer('));
      expect(migration, contains("'kind', 'transfer'"));
      expect(migration, contains('transfer_requires_direct_thread'));
      // A group transfer would be ambiguous, so it must be rejected server-side.
      expect(migration, contains('function public.thread_member_count'));
    });

    test('both chat renderers draw the transfer bubble and the direct composer offers it', () {
      final direct = File('lib/screens/contacts_page.dart').readAsStringSync();
      final group = File('lib/screens/group_chat_page.dart').readAsStringSync();
      for (final page in [direct, group]) {
        expect(page, contains("meta['kind'] == 'transfer'"));
        expect(page, contains('ChatTransferBubble'));
      }
      expect(direct, contains('showSendTransferSheet'));
      expect(group, contains('showSendTransferSheet'));
    });

    test('official store account chat is server-driven and routed as its own type', () {
      final migration = File('supabase/migrations/20261028030000_store_official_account_v1.sql').readAsStringSync();
      final service = File('lib/services/store_chat_service.dart').readAsStringSync();
      final page = File('lib/screens/store_chat_page.dart').readAsStringSync();
      final conversations = File('lib/screens/conversations_page.dart').readAsStringSync();
      // Store replies come from SECURITY DEFINER RPCs; the client never inserts.
      expect(migration, contains('function public.start_store_thread'));
      expect(migration, contains('function public.store_chat_action'));
      expect(migration, contains('function public.store_chat_store'));
      expect(migration, contains("thread_type, title"));
      expect(migration, contains("'store'"));
      // Store auto-replies are system messages, so sender must be nullable.
      expect(migration, contains('alter column sender_id drop not null'));
      expect(service, contains("rpc('start_store_thread'"));
      expect(service, contains("rpc('store_chat_action'"));
      expect(service, isNot(contains("from('chat_messages').insert")));
      expect(page, contains("'store_menu'"));
      // A store thread must route to StoreChatPage, not the support fallback.
      expect(conversations, contains("type == 'store'"));
      expect(conversations, contains('StoreChatPage('));
      // The store page exposes the "message the store" entry point.
      final storePage = File('lib/screens/store_detail_page.dart').readAsStringSync();
      expect(storePage, contains('StoreChatService().start'));
      expect(storePage, contains('StoreChatPage('));
    });

    test('live commerce attaches a shelf and reuses the audited checkout', () {
      final migration = File('supabase/migrations/20261028040000_live_room_products_v1.sql').readAsStringSync();
      final service = File('lib/services/live_service.dart').readAsStringSync();
      final page = File('lib/screens/live_rooms_page.dart').readAsStringSync();
      // The shelf lives in its own table; only the host manages it server-side.
      expect(migration, contains('create table if not exists public.live_room_products'));
      expect(migration, contains('function public.live_room_products_add'));
      expect(migration, contains('function public.live_room_products_remove'));
      expect(migration, contains('function public.live_room_products_list'));
      expect(migration, contains('not_room_host'));
      // No money movement is re-implemented for live: it reuses the cart.
      expect(migration, isNot(contains('wallet_debit_internal')));
      expect(service, contains("rpc('live_room_products_list'"));
      expect(service, contains("rpc('live_room_products_add'"));
      // The room page adds to the existing cart and opens the normal checkout.
      expect(page, contains('CatalogService().addToCart'));
      expect(page, contains('CartPage()'));
      expect(page, contains('_shelfStrip'));
      expect(page, contains('_manageShelf'));
    });

    test('mini-program launcher offers search, favorites and recents', () {
      final page = File('lib/screens/mini_programs_page.dart').readAsStringSync();
      final prefs = File('lib/core/mini_programs_prefs.dart').readAsStringSync();
      expect(page, contains('class MiniProgramsPage extends StatefulWidget'));
      expect(page, contains('MiniProgramsPrefs.markUsed'));
      expect(page, contains('MiniProgramsPrefs.toggleFavorite'));
      expect(page, contains('ابحث عن خدمة'));
      expect(prefs, contains('mini_programs_recent'));
      expect(prefs, contains('mini_programs_favorites'));
      expect(prefs, contains('SharedPreferences'));
    });

    test('mini programs are a real platform backed by a staff-gated registry', () {
      // The launcher must read a database catalog instead of only a hard-coded
      // list, so new mini apps can ship without a client release.
      final page = File('lib/screens/mini_programs_page.dart').readAsStringSync();
      expect(page, contains('MiniProgramsService'));
      expect(page, contains('miniProgramDestination'));
      expect(page, contains("route.startsWith('screen:')"));

      final service = File('lib/services/mini_programs_service.dart').readAsStringSync();
      expect(service, contains("rpc('mini_programs_list'"));
      expect(service, contains("rpc('mini_program_register_use'"));
      expect(service, contains("from('mini_programs').insert"));
      expect(service, contains('static String slugify'));

      final migration = File('supabase/migrations/20261101010000_mini_programs_v1.sql').readAsStringSync();
      expect(migration, contains('create table if not exists public.mini_programs'));
      expect(migration, contains('private.is_platform_staff()'));
      expect(migration, contains('create or replace function public.mini_programs_list'));
      expect(migration, contains('grant execute on function public.mini_programs_list'));
      expect(migration, contains('enable row level security'));
      expect(migration, contains('on conflict (id) do update'));
    });

    test('mini-program publishing is staff-gated in UI and database', () {
      final publish = File('lib/screens/mini_program_publish_page.dart').readAsStringSync();
      expect(publish, contains('canOpenDeveloperCenter'));
      expect(publish, contains('MiniProgramsService().register'));
      expect(publish, contains('نشر البرامج المصغّرة متاح لفريق المنصة فقط'));

      final control = File('lib/screens/platform_control_page.dart').readAsStringSync();
      expect(control, contains("import 'mini_program_publish_page.dart';"));
      expect(control, contains('MiniProgramPublishPage()'));

      // The registry's write policies must be staff-only, not self-service.
      final migration = File('supabase/migrations/20261101010000_mini_programs_v1.sql').readAsStringSync();
      final insertPolicy = migration.substring(migration.indexOf('mini_programs_insert'), migration.indexOf('mini_programs_update'));
      expect(insertPolicy, contains('private.is_platform_staff()'));
    });

    test('smart scan routes payment, store, product and links', () {
      final service = File('lib/services/smart_scan_service.dart').readAsStringSync();
      final search = File('lib/screens/search_page.dart').readAsStringSync();
      final wallet = File('lib/screens/wallet_qr_page.dart').readAsStringSync();
      expect(service, contains('enum SmartScanKind'));
      expect(service, contains("host == 'pay'"));
      expect(service, contains("host == 'store'"));
      expect(service, contains("host == 'product'"));
      expect(service, contains('_productByCode'));
      // The search page routes by kind instead of always searching.
      expect(search, contains('SmartScanService().resolve'));
      expect(search, contains('SmartScanKind.payment'));
      expect(search, contains('WalletQrPage(initialPayeeUid'));
      expect(search, contains('StoreDetailPage('));
      expect(search, contains('ProductDetailPage('));
      // A scanned payment code opens the pay sheet for that payee.
      expect(wallet, contains('initialPayeeUid'));
    });

    test('group QR join is server-side and rotates safely', () {
      final migration = File('supabase/migrations/20261029010000_group_qr_join_v1.sql').readAsStringSync();
      final service = File('lib/services/group_join_service.dart').readAsStringSync();
      final page = File('lib/screens/group_qr_page.dart').readAsStringSync();
      // Codes live on the thread, unique per group; membership stays server-side.
      expect(migration, contains('add column if not exists join_code'));
      expect(migration, contains('create unique index if not exists chat_threads_join_code_key'));
      expect(migration, contains('function public.join_group_by_code'));
      expect(migration, contains('function public.group_join_code'));
      expect(migration, contains('security definer'));
      expect(migration, contains('on conflict do nothing'));
      expect(migration, contains("raise exception 'invalid_code'"));
      expect(migration, contains('revoke all on function public.join_group_by_code'));
      // The client only calls RPCs; it never inserts into chat_members.
      expect(service, contains("rpc('join_group_by_code'"));
      expect(service, contains("rpc('group_join_code'"));
      expect(service, isNot(contains('from(\'chat_members\')')));
      // The QR page offers copy and rotate.
      expect(page, contains('QrImageView('));
      expect(page, contains('GroupJoinService.payload'));
      expect(page, contains('_rotate'));
      // The contacts page and smart scan both expose the join entry point.
      final contacts = File('lib/screens/contacts_page.dart').readAsStringSync();
      expect(contacts, contains('_joinGroupByCode'));
      expect(contacts, contains('GroupJoinService.extractCode'));
      final scan = File('lib/services/smart_scan_service.dart').readAsStringSync();
      expect(scan, contains('SmartScanKind.group'));
      expect(scan, contains("host == 'group'"));
    });

    test('chat reactions are membership-scoped and realtime', () {
      final migration = File('supabase/migrations/20261029020000_chat_emoji_reactions_v1.sql').readAsStringSync();
      // Reactions live in their own table with a denormalised thread_id.
      expect(migration, contains('create table if not exists public.message_reactions'));
      expect(migration, contains('unique (message_id, user_id, emoji)'));
      expect(migration, contains('function private.is_message_member'));
      expect(migration, contains('security definer'));
      // RLS: members only, you can only add/remove your own reaction.
      expect(migration, contains('alter table public.message_reactions enable row level security'));
      expect(migration, contains('message_reactions_insert'));
      expect(migration, contains('user_id = auth.uid()::text'));
      expect(migration, contains('revoke all on table public.message_reactions from anon'));
      expect(migration, contains('alter publication supabase_realtime add table public.message_reactions'));
      // UI wires the picker and the reaction bar into the chat page.
      final page = File('lib/screens/group_chat_page.dart').readAsStringSync();
      expect(page, contains('ChatReactionBar('));
      expect(page, contains('EmojiPicker('));
      expect(page, contains("from('message_reactions')"));
      expect(page, contains('_toggleReaction'));
      expect(page, contains('_pickReaction'));
      final picker = File('lib/widgets/emoji_picker.dart').readAsStringSync();
      expect(picker, contains('class EmojiPicker'));
      expect(picker, contains('onEmoji'));
      final bar = File('lib/widgets/chat_reaction_bar.dart').readAsStringSync();
      expect(bar, contains('class ChatReactionBar'));
      expect(bar, contains('onToggle'));
    });

    test('visual product search offers gallery, camera and Google, then uploads', () {
      final service = File('lib/services/visual_search_service.dart').readAsStringSync();
      // Three sources: gallery and camera go through image_picker.
      expect(service, contains('enum VisualSource { gallery, camera }'));
      expect(service, contains('ImageSource.camera'));
      expect(service, contains('ImageSource.gallery'));
      // The picture is uploaded to the public media bucket under the user's folder.
      expect(service, contains("from('media').uploadBinary("));
      // Vision request is sent to the gateway as an image_url part.
      expect(service, contains("'type': 'image_url'"));
      expect(service, contains("invoke('ai-gateway'"));
      // Catalog search is status-scoped and sanitised through the shared parser.
      expect(service, contains("from('products')"));
      expect(service, contains("eq('status', 'active')"));
      expect(service, contains('static String parseGuess'));

      final page = File('lib/screens/search_page.dart').readAsStringSync();
      expect(page, contains('_startVisualSearch'));
      expect(page, contains('VisualSource.gallery'));
      expect(page, contains('VisualSource.camera'));
      expect(page, contains('_openGoogleLens'));
      expect(page, contains('lens.google.com'));
    });

    test('official contact channels are WhatsApp, phone and email', () {
      final contact = File('lib/screens/contact_us_page.dart').readAsStringSync();
      expect(contact, contains("whatsappNumber = '967783482882'"));
      expect(contact, contains("displayPhone = '00967783482882'"));
      expect(contact, contains("email = 'albyysks@gmail.com'"));
      expect(contact, contains('https://wa.me/'));
      expect(contact, contains('tel:'));
      expect(contact, contains('mailto:'));

      final account = File('lib/screens/account_center_page.dart').readAsStringSync();
      expect(account, contains('const ContactUsPage()'));
      expect(account, contains('تواصل معنا'));
    });

    test('account deletion is available in-app and on the public site', () {
      // Google Play requires both surfaces for any app that creates accounts.
      final account = File('lib/screens/account_center_page.dart').readAsStringSync();
      expect(account, contains('حذف الحساب نهائياً'));
      expect(account, contains('_confirmDeleteAccount'));
      expect(account, contains('_auth.deleteAccount()'));

      final auth = File('lib/services/auth_service.dart').readAsStringSync();
      expect(auth, contains("functions.invoke('delete-account')"));
      expect(
        auth.indexOf("functions.invoke('delete-account')") < auth.indexOf('await signOut();', auth.indexOf('deleteAccount')),
        isTrue,
        reason: 'the session token must still be valid when the function is called',
      );

      final fn = File('supabase/functions/delete-account/index.ts').readAsStringSync();
      expect(fn, contains('auth.getUser(token)'),
          reason: 'target must come from the verified token, never the request body');
      expect(fn, isNot(contains('body.uid')), reason: 'no caller-supplied target id');
      expect(fn, contains('owner_account_protected'));
      expect(fn, contains('admin.auth.admin.deleteUser'));
      expect(fn, contains("from(\"account_deletions\")"));

      final page = File('store/site/delete-account.html').readAsStringSync();
      expect(page, contains('حذف الحساب'));
      expect(page, contains('/functions/v1/delete-account'));
      expect(page, isNot(contains('service_role')));
      expect(page, contains('config.js'),
          reason: 'the project reference is injected at deploy time, not committed');

      final privacy = File('store/site/privacy.html').readAsStringSync();
      expect(privacy, contains('delete-account.html'));
      final index = File('store/site/index.html').readAsStringSync();
      expect(index, contains('delete-account.html'));
    });

    test('deleting an auth user removes the profile and its cascades', () {
      // public.users.uid is text and has no FK to auth.users, so without the
      // mirror delete trigger every user-owned row survived "deletion".
      final migration =
          File('supabase/migrations/20261201020000_account_deletion_v1.sql').readAsStringSync();
      expect(migration, contains('on_auth_user_deleted_profile'));
      expect(migration, contains('after delete on auth.users'));
      expect(migration, contains('delete from public.users where uid = old.id::text'));
      expect(migration, contains('security definer'));
      expect(migration, contains("set search_path = ''"),
          reason: 'SECURITY DEFINER requires an explicit search_path');
    });

    test('the Android manifest pins the store identity and permissions', () {
      final tool = File('tools/configure_android_manifest.py').readAsStringSync();
      expect(tool, contains('android.permission.INTERNET'),
          reason: 'the Flutter template declares no permissions in the release manifest');
      expect(tool, contains('APP_LABEL = "الفائق يمن"'));
      expect(tool, contains('ic_launcher_foreground'));

      final label = RegExp(r'APP_LABEL = "([^"]+)"').firstMatch(tool)?.group(1);
      expect(label, isNot(contains('_')), reason: 'the package name must not leak into the launcher');

      // Every workflow that generates the Android project must run the tool,
      // otherwise the fix silently disappears from the shipped AAB.
      for (final name in [
        'android-release.yml',
        'build_apk.yml',
        'flutter_build.yml',
      ]) {
        final workflow = File('.github/workflows/$name').readAsStringSync();
        if (!workflow.contains('flutter create . --platforms android')) continue;
        expect(workflow, contains('tools/configure_android_manifest.py'),
            reason: '$name regenerates android/ and must re-apply the manifest');
      }
    });
  });
}
