import '../services/supabase_service.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
import 'package:flutter/material.dart';

import '../core/app_sections.dart';
import '../services/auth_service.dart';
import 'admin_data_entry.dart';
import 'admin_user_management_page.dart';
import 'ai_assistant_page.dart';
import 'cart_page.dart';
import 'bulk_product_import_page.dart';
import 'developer_page.dart';
import 'dispatch_center_page.dart';
import 'driver_applications_review_page.dart';
import 'fx_rates_page.dart';
import 'location_picker_page.dart';
import 'local_payment_review_page.dart';
import 'merchant_approval_page.dart';
import 'merchant_applications_review_page.dart';
import 'merchant_invites_page.dart';
import 'merchant_portal_page.dart';
import 'platform_control_page.dart';
import 'site_updates_page.dart';
import 'wallet_deposits_review_page.dart';
import 'wallet_vouchers_page.dart';
import 'whatsapp_automation_page.dart';

class AdminDashboard extends StatelessWidget {
  const AdminDashboard({super.key});

  Future<void> _signOut(BuildContext context) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('تسجيل الخروج'),
        content: const Text('هل تريد تسجيل الخروج من حساب المالك؟'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('إلغاء')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('تسجيل الخروج')),
        ],
      ),
    );
    if (confirmed == true) await AuthService().signOut();
  }

  @override
  Widget build(BuildContext context) {
    return Directionality(
      textDirection: TextDirection.rtl,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('مركز الإدارة', style: TextStyle(fontWeight: FontWeight.w900)),
          actions: [
            IconButton(tooltip: 'الخريطة', onPressed: () => _open(context, LocationPickerPage(title: 'خريطة المنصة')), icon: const Icon(Icons.map_outlined)),
            IconButton(tooltip: 'السلة', onPressed: () => _open(context, CartPage()), icon: const Icon(Icons.shopping_cart_outlined)),
            IconButton(tooltip: 'تسجيل الخروج للمالك', onPressed: () => _signOut(context), icon: const Icon(Icons.logout_outlined)),
            IconButton(tooltip: 'تحديث المؤشرات', onPressed: () => (context as Element).markNeedsBuild(), icon: const Icon(Icons.refresh)),
          ],
        ),
        body: FutureBuilder<bool>(
          future: AuthService().hasAdminClaim(),
          builder: (context, access) {
            if (access.connectionState == ConnectionState.waiting) return const Center(child: CircularProgressIndicator());
            if (access.data != true) return const Center(child: Padding(padding: EdgeInsets.all(24), child: Text('الوصول إلى مركز الإدارة يتطلب صلاحية admin.', textAlign: TextAlign.center)));
            return ListView(
              padding: const EdgeInsets.fromLTRB(16, 14, 16, 30),
              children: [
                _hero(context),
                const SizedBox(height: 14),
                _liveOverview(),
                const SizedBox(height: 12),
                _loginActivity(),
                const SizedBox(height: 12),
                Card(
                  child: ListTile(
                    leading: const CircleAvatar(child: Icon(Icons.logout_outlined)),
                    title: const Text('تسجيل خروج حساب المالك', style: TextStyle(fontWeight: FontWeight.w900)),
                    subtitle: const Text('إنهاء جلسة حساب المالك والعودة إلى صفحة تسجيل الدخول'),
                    trailing: const Icon(Icons.chevron_left),
                    onTap: () => _signOut(context),
                  ),
                ),
                const SizedBox(height: 18),
                const Text('التشغيل السريع', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w900)),
                const SizedBox(height: 10),
                _grid(context),
                const SizedBox(height: 18),
                const Text('الإدارة الأساسية', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w900)),
                const SizedBox(height: 8),
                _ActionCard(icon: Icons.manage_accounts_outlined, title: 'المستخدمون والأدوار', subtitle: 'إدارة الأدوار والصلاحيات وتعطيل الحسابات وإلغاء الجلسات', onTap: () => _open(context, AdminUserManagementPage())),
                _ActionCard(icon: Icons.tune_outlined, title: 'مركز تشغيل المنصة', subtitle: 'الأقسام، الدفع، التجار والإعدادات التشغيلية', onTap: () => _open(context, PlatformControlPage())),
                _ActionCard(icon: Icons.currency_exchange, title: 'أسعار الصرف', subtitle: 'ضبط سعر صرف الدولار مقابل الريال اليمني والسعودي فورياً', onTap: () => _open(context, const FxRatesPage())),
                _ActionCard(icon: Icons.card_giftcard, title: 'رموز شحن المحفظة', subtitle: 'إصدار رموز شحن مدفوعة وتتبّع استخدامها', onTap: () => _open(context, const WalletVouchersPage())),
                _ActionCard(icon: Icons.message_outlined, title: 'أتمتة واتساب', subtitle: 'استقبال منتجات التجار عبر WhatsApp Business وربطها بالمتجر', onTap: () => _open(context, WhatsAppAutomationPage())),
                _ActionCard(icon: Icons.fact_check_outlined, title: 'اعتماد المتاجر', subtitle: 'مراجعة واعتماد طلبات التجار', onTap: () => _open(context, MerchantApprovalPage())),
                _ActionCard(icon: Icons.person_add_alt_outlined, title: 'طلبات التجار الجديدة', subtitle: 'مراجعة طلبات الانضمام الذاتي كتاجر', onTap: () => _open(context, const MerchantApplicationsReviewPage())),
                _ActionCard(icon: Icons.campaign_outlined, title: 'تحديثات الصفحة الرئيسية', subtitle: 'نشر أخبار وعروض تظهر فوراً في قسم «آخر تحديثات الفائق»', onTap: () => _open(context, const SiteUpdatesPage())),
                _ActionCard(icon: Icons.receipt_long_outlined, title: 'مراجعة الحوالات المحلية', subtitle: 'تأكيد أو رفض إشعارات التحويل البنكي ودفع الطلبات', onTap: () => _open(context, const LocalPaymentReviewPage())),
                _ActionCard(icon: Icons.account_balance_outlined, title: 'اعتماد إيداعات المحفظة', subtitle: 'مراجعة طلبات الإيداع عبر بنك الكريمي واعتمادها لإضافة الرصيد', onTap: () => _open(context, const WalletDepositsReviewPage())),
                _ActionCard(icon: Icons.add_link, title: 'التجار والروابط', subtitle: 'إنشاء وإدارة دعوات التجار', onTap: () => _open(context, MerchantInvitesPage())),
                _ActionCard(icon: Icons.storefront_outlined, title: 'مركز التاجر', subtitle: 'الكتالوج والمنتجات والطلبات', onTap: () => _open(context, MerchantPortalPage())),
                _ActionCard(icon: Icons.add_business_outlined, title: 'إدخال البيانات', subtitle: 'إضافة المتاجر والمنتجات مع تحديد موقع المتجر على الخريطة', onTap: () => _open(context, AdminDataEntry())),
                _ActionCard(icon: Icons.table_view_outlined, title: 'استيراد Excel بالجملة', subtitle: 'رفع Excel/CSV ومعاينة الأصناف ثم اعتمادها دفعة واحدة', onTap: () => _open(context, const BulkProductImportPage())),
                _ActionCard(icon: Icons.local_shipping_outlined, title: 'التوزيع والمندوبون', subtitle: 'تشغيل التوزيع ومتابعة الطلبات', onTap: () => _open(context, DispatchCenterPage())),
                _ActionCard(icon: Icons.person_add_alt, title: 'طلبات المندوبين الجديدة', subtitle: 'مراجعة طلبات الانضمام الذاتي كمندوب توصيل', onTap: () => _open(context, const DriverApplicationsReviewPage())),
                _ActionCard(icon: Icons.code_outlined, title: 'مركز المطور والأمن', subtitle: 'الفحص، سجل التدقيق، وتقارير الحماية', onTap: () => _open(context, DeveloperPage())),
                _ActionCard(icon: Icons.auto_awesome, title: 'ذكاء الفائق', subtitle: 'مساعد المنصة: بحث، طلبات، سلة، وتنفيذ خدمات بتأكيدك', onTap: () => _open(context, const AiAssistantPage())),
                const SizedBox(height: 18),
                const Text('الأقسام الحالية', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w900)),
                const SizedBox(height: 8),
                Card(child: Column(children: appSections.map((section) => ListTile(leading: const Icon(Icons.check_circle_outline), title: Text(section.title, style: const TextStyle(fontWeight: FontWeight.w700)), subtitle: Text(section.id))).toList())),
              ],
            );
          },
        ),
      ),
    );
  }

  Widget _hero(BuildContext context) => Card(
        clipBehavior: Clip.antiAlias,
        child: Container(
          padding: const EdgeInsets.all(20),
          decoration: const BoxDecoration(gradient: LinearGradient(begin: Alignment.topRight, end: Alignment.bottomLeft, colors: [Color(0xFF0B6E4F), Color(0xFF124E78)])),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Row(children: [Icon(Icons.admin_panel_settings_outlined, color: Colors.white, size: 34), SizedBox(width: 10), Text('الإدارة الآمنة', style: TextStyle(color: Colors.white, fontSize: 24, fontWeight: FontWeight.w900))]),
            const SizedBox(height: 10),
            const Text('تحكم في تشغيل الفائق يمن من مكان واحد', style: TextStyle(color: Colors.white, fontSize: 17, fontWeight: FontWeight.w700)),
            const SizedBox(height: 6),
            const Text('الصلاحيات الحقيقية تظل مفروضة من Supabase Auth وRLS وسياسات الخادم.', style: TextStyle(color: Colors.white70, height: 1.45)),
            const SizedBox(height: 14),
            FilledButton.icon(onPressed: () => _open(context, DeveloperPage()), icon: const Icon(Icons.health_and_safety_outlined), label: const Text('فحص أمان المنصة')),
          ]),
        ),
      );

  Widget _liveOverview() => FutureBuilder<_AdminStats>(
        future: _loadStats(),
        builder: (context, snapshot) {
          if (snapshot.connectionState == ConnectionState.waiting) return const Card(child: Padding(padding: EdgeInsets.all(20), child: Center(child: CircularProgressIndicator())));
          if (snapshot.hasError) return const Card(child: ListTile(leading: Icon(Icons.warning_amber_outlined), title: Text('تعذر تحميل المؤشرات'), subtitle: Text('تحقق من اتصال Supabase وصلاحيات حساب الإدارة.')));
          final stats = snapshot.data!;
          return Card(child: Padding(padding: const EdgeInsets.all(14), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text('مؤشرات الحسابات والتشغيل', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w900)),
            const SizedBox(height: 6),
            const Text('المتواجدون الآن = حسابات أرسلت نبضة حضور خلال آخر دقيقتين.', style: TextStyle(fontSize: 12, color: Colors.grey)),
            const SizedBox(height: 10),
            Row(children: [Expanded(child: _Metric(label: 'الحسابات المسجلة', value: stats.users, icon: Icons.people_outline)), const SizedBox(width: 8), Expanded(child: _Metric(label: 'سجلوا الدخول', value: stats.loggedInUsers, icon: Icons.login)), const SizedBox(width: 8), Expanded(child: _Metric(label: 'المتواجدون الآن', value: stats.onlineUsers, icon: Icons.wifi_tethering))]),
            const SizedBox(height: 8),
            Row(children: [Expanded(child: _Metric(label: 'المنتجات', value: stats.products, icon: Icons.inventory_2_outlined)), const SizedBox(width: 8), Expanded(child: _Metric(label: 'الطلبات', value: stats.orders, icon: Icons.receipt_long_outlined)), const SizedBox(width: 8), Expanded(child: _Metric(label: 'عمليات المحفظة', value: stats.walletOperations, icon: Icons.account_balance_wallet_outlined))]),
            const SizedBox(height: 8),
            Row(children: [Expanded(child: _Metric(label: 'سجل الدخول', value: stats.loginEvents, icon: Icons.login_outlined)), const SizedBox(width: 8), Expanded(child: _Metric(label: 'سجل التدقيق', value: stats.auditLogs, icon: Icons.fact_check_outlined))]),
          ])));
        },
      );

  Widget _loginActivity() => StreamBuilder<List<Map<String, dynamic>>>(
        stream: SupabaseService.client.from('login_events').stream(primaryKey: ['id']).order('created_at', ascending: false).limit(50),
        builder: (context, snapshot) {
          if (snapshot.connectionState == ConnectionState.waiting) {
            return const Card(child: Padding(padding: EdgeInsets.all(16), child: Center(child: CircularProgressIndicator())));
          }
          if (snapshot.hasError) {
            return const Card(child: ListTile(title: Text('سجل الدخول'), subtitle: Text('تعذر قراءة سجل الدخول. تحقق من صلاحيات المالك.')));
          }
          final docs = snapshot.data ?? const <Map<String, dynamic>>[];
          return Card(
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  const Expanded(child: Text('سجل دخول المستخدمين', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w900))),
                  Text('\${docs.length} حدث حديث', style: const TextStyle(fontSize: 12, color: Colors.grey)),
                ]),
                const SizedBox(height: 6),
                const Text('يُسجّل الدخول الحقيقي من الخادم مع البريد الإلكتروني للحساب.', style: TextStyle(fontSize: 12, color: Colors.grey)),
                const SizedBox(height: 8),
                if (docs.isEmpty)
                  const Padding(padding: EdgeInsets.all(12), child: Text('لا توجد أحداث دخول مسجلة بعد.'))
                else
                  ...docs.map((doc) {
                    final d = doc;
                    final email = (d['email'] ?? 'بدون بريد').toString();
                    final provider = (d['provider'] ?? 'unknown').toString();
                    final ts = d['login_at'] ?? d['created_at'];
                    final when = ts is String ? DateTime.tryParse(ts)?.toLocal().toString() ?? ts : 'جارٍ تسجيل الوقت';
                    return ListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      leading: const CircleAvatar(child: Icon(Icons.login, size: 18)),
                      title: Text(email, style: const TextStyle(fontWeight: FontWeight.w700)),
                      subtitle: Text('الدخول: $when\nالمزوّد: $provider'),
                    );
                  }),
              ]),
            ),
          );
        },
      );

  Widget _grid(BuildContext context) {
    final actions = <_QuickAction>[
      _QuickAction(Icons.manage_accounts, 'المستخدمون', () => _open(context, AdminUserManagementPage())),
      _QuickAction(Icons.store, 'اعتماد المتاجر', () => _open(context, MerchantApprovalPage())),
      _QuickAction(Icons.add_business, 'إضافة بيانات', () => _open(context, AdminDataEntry())),
      _QuickAction(Icons.table_view_outlined, 'استيراد Excel', () => _open(context, const BulkProductImportPage())),
      _QuickAction(Icons.map_outlined, 'خريطة المتاجر', () => _open(context, LocationPickerPage(title: 'خريطة المنصة'))),
      _QuickAction(Icons.account_balance_wallet_outlined, 'الدفع والمحافظ', () => _open(context, PlatformControlPage())),
      _QuickAction(Icons.delivery_dining_outlined, 'التوزيع', () => _open(context, DispatchCenterPage())),
      _QuickAction(Icons.security_outlined, 'الأمن والتدقيق', () => _open(context, DeveloperPage())),
    ];
    return GridView.builder(shrinkWrap: true, physics: const NeverScrollableScrollPhysics(), itemCount: actions.length, gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(crossAxisCount: 2, crossAxisSpacing: 10, mainAxisSpacing: 10, childAspectRatio: 1.55), itemBuilder: (_, index) => Card(child: InkWell(onTap: actions[index].onTap, borderRadius: BorderRadius.circular(12), child: Padding(padding: const EdgeInsets.all(12), child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [Icon(actions[index].icon, size: 28), const SizedBox(height: 8), Text(actions[index].title, textAlign: TextAlign.center, style: const TextStyle(fontWeight: FontWeight.w800))])))));
  }

  Future<_AdminStats> _loadStats() async {
    final client = SupabaseService.client;
    // PostgREST caps a response at max_rows (1000), so counting returned rows
    // silently under-reports large tables. Ask for the exact count instead.
    Future<int> exactCount(PostgrestFilterBuilder<List<Map<String, dynamic>>> q) async {
      try {
        return (await q.order('created_at').count(CountOption.exact)).count;
      } catch (_) {
        // Tables without created_at, or transient errors: fall back to rows.
        try {
          return (await q.count(CountOption.exact)).count;
        } catch (_) {
          return -1;
        }
      }
    }

    final results = await Future.wait([
      client.from('users').select('uid'),
      client.from('stores').select('id'),
      client.from('products').select('id'),
      client.from('orders').select('id'),
      client.from('wallet_operations').select('id'),
      client.from('audit_logs').select('id'),
      client.from('login_events').select('uid,login_at'),
    ]);
    final loginRows = results[6] as List;
    final uids = <String>{};
    final online = <String>{};
    // "Present now" = signed in within the last 24h. users.is_online does not
    // exist in the schema, so derive presence from the login event log.
    final cutoff = DateTime.now().toUtc().subtract(const Duration(hours: 24));
    for (final raw in loginRows) {
      final row = raw as Map;
      final uid = row['uid']?.toString();
      if (uid == null) continue;
      uids.add(uid);
      final at = DateTime.tryParse('${row['login_at']}');
      if (at != null && at.toUtc().isAfter(cutoff)) online.add(uid);
    }
    return _AdminStats(
      users: (results[0] as List).length,
      onlineUsers: online.length,
      loggedInUsers: uids.length,
      loginEvents: loginRows.length,
      stores: (results[1] as List).length,
      products: await exactCount(client.from('products').select('id')),
      orders: await exactCount(client.from('orders').select('id')),
      walletOperations: await exactCount(client.from('wallet_operations').select('id')),
      auditLogs: await exactCount(client.from('audit_logs').select('id')),
    );
  }

  static void _open(BuildContext context, Widget page) => Navigator.push(context, MaterialPageRoute(builder: (_) => page));
}

class _AdminStats {
  final int users;
  final int onlineUsers;
  final int loggedInUsers;
  final int loginEvents;
  final int stores;
  final int products;
  final int orders;
  final int walletOperations;
  final int auditLogs;
  const _AdminStats({required this.users, required this.onlineUsers, required this.loggedInUsers, required this.loginEvents, required this.stores, required this.products, required this.orders, required this.walletOperations, required this.auditLogs});
}

class _Metric extends StatelessWidget {
  final String label;
  final int value;
  final IconData icon;
  const _Metric({required this.label, required this.value, required this.icon});
  @override
  Widget build(BuildContext context) => Container(padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 6), decoration: BoxDecoration(border: Border.all(color: Colors.grey.shade300), borderRadius: BorderRadius.circular(14)), child: Column(children: [Icon(icon, size: 22), const SizedBox(height: 5), Text(value < 0 ? '—' : '$value', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w900)), Text(label, textAlign: TextAlign.center, style: const TextStyle(fontSize: 10))]));
}

class _QuickAction { final IconData icon; final String title; final VoidCallback onTap; const _QuickAction(this.icon, this.title, this.onTap); }
class _ActionCard extends StatelessWidget { final IconData icon; final String title; final String subtitle; final VoidCallback onTap; const _ActionCard({required this.icon, required this.title, required this.subtitle, required this.onTap}); @override Widget build(BuildContext context) => Card(child: ListTile(contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 5), leading: CircleAvatar(child: Icon(icon)), title: Text(title, style: const TextStyle(fontWeight: FontWeight.w800)), subtitle: Text(subtitle), trailing: const Icon(Icons.chevron_left), onTap: onTap)); }
