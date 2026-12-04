import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

// Guards the "run without automation" path: the developer centre must never
// report a successful automation run when the worker did not accept it.
void main() {
  final control = File('supabase/functions/developer-control/index.ts');
  final worker = File('supabase/functions/automation-worker/index.ts');

  test('developer control reports a failed worker run as failed', () {
    final source = control.readAsStringSync();
    expect(source, contains('const workerOk=r.ok&&data?.ok===true;'),
        reason: 'a 2xx with ok:false must not be treated as an accepted run');
    expect(source, contains('workerOk?202:500'),
        reason: 'the failed run must answer 500 so the app can tell the user');
  });

  test('developer page surfaces the worker reason instead of claiming success', () {
    final page = File('lib/screens/developer_page.dart').readAsStringSync();
    expect(page, contains("if(data['ok']!=true)"),
        reason: 'the page must check ok before reporting success');
    expect(page, contains('لم تُنفَّذ الأتمتة'),
        reason: 'a failed run needs a failure message, not a success message');
  });

  test('the n8n endpoint can be disabled from the app', () {
    final source = control.readAsStringSync();
    expect(source, contains('"set_automation_enabled"'),
        reason: 'the owner needs a switch to stop sending events to n8n');
    expect(source, contains('enabled:endpoint?.enabled===true'),
        reason: 'automation_status must report the live enabled flag');
  });

  test('a disabled endpoint stops the relay, not the built-in actions', () {
    final source = worker.readAsStringSync();
    expect(source, isNot(contains('state: "disabled"')),
        reason: 'a disabled endpoint must not short-circuit the worker: the '
            'built-in actions are the work, the relay is optional');
    expect(source, contains('externalEndpointUsable'),
        reason: 'the enabled flag must gate the relay, not the whole handler');
    expect(source, contains('if (!relayUsable)'),
        reason: 'the external send must be the only thing the flag blocks');
    expect(
        source,
        isNot(contains(
            'return Response.json({ ok: true, processed: 0, state: "disabled" })')),
        reason: 'reporting success with processed:0 was the bug this guards');
  });

  test('orders are recorded locally and never depend on n8n', () {
    final migration =
        File('supabase/migrations/20260929010000_order_created_transactional_event.sql')
            .readAsStringSync();
    expect(migration, contains('insert into public.automation_event_inbox'),
        reason: 'order.created must be written in the same transaction');
    expect(migration, isNot(contains('net.http_post')),
        reason: 'order creation must not make a network call to n8n');
  });
}
