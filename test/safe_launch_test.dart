import 'package:flutter_test/flutter_test.dart';
import 'package:alfaeq_yemen/core/safe_launch.dart';

void main() {
  group('safeLaunchUri', () {
    test('accepts http and https links with a host', () {
      expect(safeLaunchUri('https://alfaeq.example/store')?.host, 'alfaeq.example');
      expect(safeLaunchUri('http://alfaeq.example')?.scheme, 'http');
    });

    test('accepts tel and mailto links', () {
      expect(safeLaunchUri('tel:+967771234567')?.scheme, 'tel');
      expect(safeLaunchUri('mailto:help@alfaeq.example')?.scheme, 'mailto');
    });

    test('rejects script and data schemes', () {
      expect(safeLaunchUri('javascript:alert(1)'), isNull);
      expect(safeLaunchUri('JavaScript:alert(1)'), isNull);
      expect(safeLaunchUri('data:text/html,<script>alert(1)</script>'), isNull);
      expect(safeLaunchUri('file:///etc/passwd'), isNull);
    });

    test('rejects relative and empty values', () {
      expect(safeLaunchUri(null), isNull);
      expect(safeLaunchUri(''), isNull);
      expect(safeLaunchUri('   '), isNull);
      expect(safeLaunchUri('/store/product/1'), isNull);
      expect(safeLaunchUri('store/product/1'), isNull);
    });

    test('rejects http links without a host', () {
      expect(safeLaunchUri('https://'), isNull);
      expect(safeLaunchUri('http:///path'), isNull);
    });

    test('trims surrounding whitespace', () {
      expect(safeLaunchUri('  https://alfaeq.example  ')?.host, 'alfaeq.example');
    });
  });
}
