import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:alfaeq_yemen/services/catalog_service.dart';

/// Buyers should see products they can recognise first. Every catalogue query
/// therefore puts rows with a photo ahead of rows without one, keeping the
/// name order inside each group.
void main() {
  CatalogDocument product(String name, {String? image}) => CatalogDocument(
        id: name,
        data: {'name': name, 'image_url': image},
      );

  group('hasImage', () {
    test('a real URL counts as an image', () {
      expect(CatalogService.hasImage({'image_url': 'https://cdn/x.jpg'}), isTrue);
    });

    test('a missing, blank, or null-like value does not', () {
      expect(CatalogService.hasImage({}), isFalse);
      expect(CatalogService.hasImage({'image_url': ''}), isFalse);
      expect(CatalogService.hasImage({'image_url': '   '}), isFalse);
      expect(CatalogService.hasImage({'image_url': 'null'}), isFalse);
      expect(CatalogService.hasImage({'image_url': 'NULL'}), isFalse);
      expect(CatalogService.hasImage({'image_url': 'undefined'}), isFalse);
    });

    test('legacy imageUrl and image keys are honoured', () {
      expect(CatalogService.hasImage({'imageUrl': 'https://cdn/a.jpg'}), isTrue);
      expect(CatalogService.hasImage({'image': 'https://cdn/a.jpg'}), isTrue);
    });
  });

  group('withImagesFirst', () {
    test('products with a photo come before products without one', () {
      final ordered = CatalogService.withImagesFirst([
        product('بلا صورة', image: ''),
        product('بصورة', image: 'https://cdn/1.jpg'),
        product('بلا صورة ٢'),
        product('بصورة ٢', image: 'https://cdn/2.jpg'),
      ]);

      expect(ordered.map((p) => p.data['name']).toList(), [
        'بصورة',
        'بصورة ٢',
        'بلا صورة',
        'بلا صورة ٢',
      ]);
    });

    test('name order survives inside each group', () {
      final ordered = CatalogService.withImagesFirst([
        product('أ', image: 'https://cdn/a.jpg'),
        product('ب'),
        product('ج', image: 'https://cdn/c.jpg'),
        product('د'),
      ]);

      expect(ordered.map((p) => p.data['name']).toList(), ['أ', 'ج', 'ب', 'د']);
    });

    test('an all-photo catalogue keeps its original order', () {
      final input = [product('أ', image: 'x'), product('ب', image: 'y')];
      expect(
        CatalogService.withImagesFirst(input).map((p) => p.id).toList(),
        ['أ', 'ب'],
      );
    });

    test('a catalogue with no photos keeps its original order', () {
      final input = [product('أ'), product('ب')];
      expect(
        CatalogService.withImagesFirst(input).map((p) => p.id).toList(),
        ['أ', 'ب'],
      );
    });

    test('an empty catalogue stays empty', () {
      expect(CatalogService.withImagesFirst(const []), isEmpty);
    });
  });

  group('every catalogue path orders the same way', () {
    // A screen that forgets to sort would silently break the promise, so pin
    // the call sites rather than trusting one shared helper.
    final service = File('lib/services/catalog_service.dart').readAsStringSync();

    test('the paged query sorts its result', () {
      expect(service, contains('return CatalogPage(items: withImagesFirst(items), total: total);'));
    });

    test('the limited query sorts its result', () {
      expect(service, contains('return withImagesFirst('));
    });

    test('the home store preview sorts its result', () {
      final main = File('lib/main.dart').readAsStringSync();
      expect(main, contains('CatalogService.withImagesFirst('));
    });

    test('the program catalogue re-sorts after filtering', () {
      final page = File('lib/screens/mini_programs_page.dart').readAsStringSync();
      expect(page, contains('products = CatalogService.withImagesFirst(products.where('));
    });
  });
}
