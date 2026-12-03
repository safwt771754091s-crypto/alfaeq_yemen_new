import 'package:flutter/material.dart';

/// Visual stand-in for a product that has no photo.
///
/// A plain icon makes every image-less product look identical, which is
/// useless when browsing a catalogue of thousands. This draws a stable card
/// derived from the product name: the same product always gets the same
/// colour and initials, so items stay recognisable between visits without
/// storing or fetching anything.
class ProductThumbnail extends StatelessWidget {
  const ProductThumbnail({
    super.key,
    required this.name,
    this.size = 54,
    this.borderRadius = 10,
    this.fallbackIcon = Icons.inventory_2_outlined,
  });

  final String name;

  /// Null fills the space its parent gives it, for grid cells.
  final double? size;
  final double borderRadius;
  final IconData fallbackIcon;

  static const List<List<Color>> _palettes = [
    [Color(0xFFEFF3F8), Color(0xFFD9E2EC), Color(0xFF334155)],
    [Color(0xFFFAF3EC), Color(0xFFF0DCC8), Color(0xFF7A4A28)],
    [Color(0xFFEDF7F2), Color(0xFFCFE7DC), Color(0xFF235A46)],
    [Color(0xFFF4F1FA), Color(0xFFDDD6F0), Color(0xFF48387A)],
    [Color(0xFFFAF1F4), Color(0xFFEFD7E1), Color(0xFF763049)],
    [Color(0xFFF0F6FA), Color(0xFFD3E4F0), Color(0xFF244A69)],
  ];

  List<Color> get _palette {
    if (name.trim().isEmpty) {
      return _palettes.first;
    }
    var hash = 0;
    for (final unit in name.codeUnits) {
      hash = (hash * 31 + unit) & 0x7fffffff;
    }
    return _palettes[hash % _palettes.length];
  }

  String get _initials {
    final words = name
        .replaceAll(RegExp(r'[\u064B-\u0652\u0640]'), '')
        .split(RegExp(r'\s+'))
        // \w in Dart is ASCII-only, so Arabic letters count as non-word and a
        // naive filter would drop every Arabic name. Test for letters directly.
        .where((w) => RegExp(r'[A-Za-z\u0600-\u06FF]').hasMatch(w))
        .toList();
    if (words.isEmpty) return '';
    if (words.length == 1) return words.first.characters.take(2).toString();
    return '${words[0].characters.first}${words[1].characters.first}';
  }

  @override
  Widget build(BuildContext context) {
    final palette = _palette;
    final initials = _initials;
    final fontScale = size ?? 120;

    return ClipRRect(
      borderRadius: BorderRadius.circular(borderRadius),
      child: Container(
        width: size,
        height: size,
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topRight,
            end: Alignment.bottomLeft,
            colors: [palette[0], palette[1]],
          ),
        ),
        alignment: Alignment.center,
        child: initials.isEmpty
            ? Icon(fallbackIcon, size: fontScale * 0.5, color: palette[2])
            : Text(
                initials,
                textDirection: TextDirection.rtl,
                style: TextStyle(
                  fontSize: fontScale * 0.38,
                  fontWeight: FontWeight.w800,
                  color: palette[2],
                ),
              ),
      ),
    );
  }
}

/// Image with the generated card behind it, so a broken or empty URL still
/// renders something recognisable instead of a bare icon.
class ProductImage extends StatelessWidget {
  const ProductImage({
    super.key,
    required this.imageUrl,
    required this.name,
    this.size = 54,
    this.borderRadius = 10,
    this.cacheWidth,
  });

  final String imageUrl;
  final String name;

  /// Null fills the space its parent gives it, for grid cells.
  final double? size;
  final double borderRadius;
  final int? cacheWidth;

  @override
  Widget build(BuildContext context) {
    final placeholder = ProductThumbnail(
      name: name,
      size: size,
      borderRadius: borderRadius,
    );
    if (imageUrl.trim().isEmpty) return placeholder;
    // A row can carry the literal string 'null' from a bad import; rendering it
    // would spend a request on a guaranteed 404 and flash the placeholder.
    final lower = imageUrl.trim().toLowerCase();
    if (lower == 'null' || lower == 'undefined') return placeholder;

    return ClipRRect(
      borderRadius: BorderRadius.circular(borderRadius),
      child: Image.network(
        imageUrl,
        width: size,
        height: size,
        cacheWidth: cacheWidth ?? (size == null ? null : (size! * 3).round()),
        fit: BoxFit.cover,
        errorBuilder: (_, _, _) => placeholder,
        loadingBuilder: (context, child, progress) =>
            progress == null ? child : placeholder,
      ),
    );
  }
}
