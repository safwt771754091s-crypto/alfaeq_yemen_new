import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:alfaeq_yemen/widgets/product_thumbnail.dart';

/// A product without a photo must still render something that identifies it,
/// otherwise every image-less item in the catalogue looks the same.
void main() {
  Widget host(Widget child) => MaterialApp(home: Scaffold(body: Center(child: child)));

  testWidgets('empty URL renders name-derived initials, not a bare icon', (tester) async {
    await tester.pumpWidget(host(const ProductImage(imageUrl: '', name: 'دانو حليب مجفف')));

    expect(find.text('دح'), findsOneWidget);
    expect(find.byIcon(Icons.inventory_2_outlined), findsNothing);
  });

  testWidgets('the same name always yields the same initials', (tester) async {
    await tester.pumpWidget(host(const ProductThumbnail(name: 'جبنة لاكريما')));
    final first = tester.widget<Text>(find.byType(Text)).data;

    await tester.pumpWidget(host(const ProductThumbnail(name: 'جبنة لاكريما')));
    final second = tester.widget<Text>(find.byType(Text)).data;

    expect(first, second);
    expect(first, 'جل');
  });

  testWidgets('different names can render different initials', (tester) async {
    await tester.pumpWidget(host(const ProductThumbnail(name: 'صابون غسيل')));
    final soap = tester.widget<Text>(find.byType(Text)).data;

    await tester.pumpWidget(host(const ProductThumbnail(name: 'شوكولاتة توداي')));
    final chocolate = tester.widget<Text>(find.byType(Text)).data;

    expect(soap, isNot(chocolate));
  });

  testWidgets('a name with no usable letters falls back to the icon', (tester) async {
    await tester.pumpWidget(host(const ProductThumbnail(name: '12345')));

    expect(find.byIcon(Icons.inventory_2_outlined), findsOneWidget);
  });

  testWidgets('corrupted placeholder names still render without throwing', (tester) async {
    await tester.pumpWidget(host(const ProductThumbnail(name: '؟؟؟؟؟؟؟؟ ك-ب-د ه')));

    expect(tester.takeException(), isNull);
  });

  testWidgets('image requests decode at display size', (tester) async {
    await tester.pumpWidget(host(const ProductImage(
      imageUrl: 'https://example.com/a.jpg',
      name: 'منتج',
      size: 54,
      cacheWidth: 162,
    )));

    final image = tester.widget<Image>(find.byType(Image));
    expect(image.width, 54);
    expect(image.image, isA<ResizeImage>());
    expect((image.image as ResizeImage).width, 162);
  });
}
