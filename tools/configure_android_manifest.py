#!/usr/bin/env python3
"""Harden the Android platform that `flutter create` regenerates in CI.

The Flutter template's release manifest carries only `android:label` and the
launcher activity: it declares **no** `<uses-permission>` at all. The INTERNET
permission therefore arrives only as a transitive merge from whichever plugin
happens to declare it (`google_sign_in_android` today). An app whose entire
surface is Supabase/HTTP would ship without network access if that plugin is
ever dropped or stops declaring it.

`flutter create` also writes `android:label` from the pubspec package name, so
the launcher and the Play listing would show "alfaeq_yemen" instead of the
product name. This script pins the store-visible identity and the permissions
the product actually uses, then produces the launcher and adaptive icons from
`store/play/icons/icon-512.png`.

Run from the repository root after `flutter create . --platforms android`:

    python3 tools/configure_android_manifest.py

Exit code is non-zero when the generated project lacks the expected structure,
so a template change fails the build instead of shipping a broken manifest.
"""
from __future__ import annotations

import pathlib
import sys
import xml.etree.ElementTree as ET

ANDROID_NS = "http://schemas.android.com/apk/res/android"
# Without this ElementTree serialises the namespace as ns0:, which is valid XML
# but makes the manifest unreadable next to every other Android file.
ET.register_namespace("android", ANDROID_NS)
MANIFEST = pathlib.Path("android/app/src/main/AndroidManifest.xml")
RES = pathlib.Path("android/app/src/main/res")
MASTER_ICON = pathlib.Path("store/play/icons/icon-512.png")

APP_LABEL = "الفائق يمن"
# targetSdk 36 removes the automatic INTERNET grant the legacy AIDL path relied
# on, and location/camera/notification access are all declared by the product.
PERMISSIONS = (
    "android.permission.INTERNET",
    "android.permission.ACCESS_NETWORK_STATE",
    "android.permission.ACCESS_FINE_LOCATION",
    "android.permission.ACCESS_COARSE_LOCATION",
    "android.permission.CAMERA",
    "android.permission.POST_NOTIFICATIONS",
)

# density bucket -> launcher icon edge in pixels (48dp baseline)
MIPMAP_SIZES = {
    "mipmap-mdpi": 48,
    "mipmap-hdpi": 72,
    "mipmap-xhdpi": 96,
    "mipmap-xxhdpi": 144,
    "mipmap-xxxhdpi": 192,
}
ADAPTIVE_SIZES = {
    "mipmap-mdpi": 108,
    "mipmap-hdpi": 162,
    "mipmap-xhdpi": 216,
    "mipmap-xxhdpi": 324,
    "mipmap-xxxhdpi": 432,
}
# Adaptive icons are 108dp with a 72dp safe zone; content outside the inner
# two thirds can be clipped by the launcher mask.
SAFE_ZONE = 0.66
BACKGROUND = (255, 255, 255)

ADAPTIVE_XML = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@color/ic_launcher_background" />
    <foreground android:drawable="@mipmap/ic_launcher_foreground" />
    <monochrome android:drawable="@mipmap/ic_launcher_foreground" />
</adaptive-icon>
"""


def _parse() -> ET.Element:
    if not MANIFEST.is_file():
        raise SystemExit(
            "android/app/src/main/AndroidManifest.xml is missing; "
            "run `flutter create . --platforms android --org com.alfaeq` first."
        )
    return ET.parse(MANIFEST).getroot()


def _ensure_label(root: ET.Element) -> None:
    application = root.find("application")
    if application is None:
        raise SystemExit("AndroidManifest.xml has no <application> element")
    application.set(f"{{{ANDROID_NS}}}label", APP_LABEL)


def _ensure_permissions(root: ET.Element) -> None:
    declared = {
        element.get(f"{{{ANDROID_NS}}}name")
        for element in root.findall("uses-permission")
    }
    for permission in PERMISSIONS:
        if permission in declared:
            continue
        element = ET.SubElement(root, "uses-permission")
        element.set(f"{{{ANDROID_NS}}}name", permission)
    # Camera is optional: the app also runs storefront-only on devices without one.
    features = {
        element.get(f"{{{ANDROID_NS}}}name"): element
        for element in root.findall("uses-feature")
    }
    camera = features.get("android.hardware.camera")
    if camera is None:
        camera = ET.SubElement(root, "uses-feature")
        camera.set(f"{{{ANDROID_NS}}}name", "android.hardware.camera")
    camera.set(f"{{{ANDROID_NS}}}required", "false")


def _center_artwork(image):
    """Scale the artwork to the safe zone and centre it on a square canvas.

    Adaptive icons are 108dp with a 72dp safe area, so the foreground art may
    only occupy the inner two thirds. Drawing it at full bleed gets clipped by
    the launcher mask on most devices.
    """
    from PIL import Image

    ink = image.convert("RGB").point(lambda value: 0 if value < 246 else 255).getbbox()
    if not ink:
        return image
    art = image.crop(ink)
    edge = int(image.size[0] * SAFE_ZONE)
    scale = min(edge / art.size[0], edge / art.size[1])
    art = art.resize(
        (max(1, int(art.size[0] * scale)), max(1, int(art.size[1] * scale))),
        Image.LANCZOS,
    )
    canvas = Image.new("RGBA", image.size, BACKGROUND + (255,))
    canvas.paste(
        art,
        ((image.size[0] - art.size[0]) // 2, (image.size[1] - art.size[1]) // 2),
        mask=art.split()[3],
    )
    return canvas


def _write_icons() -> None:
    try:
        from PIL import Image
    except ImportError:
        print("::warning::Pillow is unavailable; keeping the default launcher icon.")
        return
    if not MASTER_ICON.is_file():
        raise SystemExit(f"{MASTER_ICON} is missing; cannot build launcher icons.")

    master = Image.open(MASTER_ICON).convert("RGBA")
    square = Image.new("RGBA", master.size, BACKGROUND + (255,))
    square.paste(master, mask=master.split()[3])
    # The committed master has its artwork anchored to the top-left corner. A
    # launcher icon must be optically centred, so re-centre the ink before
    # resizing; otherwise both the legacy and the adaptive icon are clipped.
    square = _center_artwork(square)

    for bucket, size in MIPMAP_SIZES.items():
        target = RES / bucket
        target.mkdir(parents=True, exist_ok=True)
        square.resize((size, size), Image.LANCZOS).save(target / "ic_launcher.png")

    for bucket, size in ADAPTIVE_SIZES.items():
        target = RES / bucket
        target.mkdir(parents=True, exist_ok=True)
        square.resize((size, size), Image.LANCZOS).save(
            target / "ic_launcher_foreground.png"
        )

    (RES / "values").mkdir(parents=True, exist_ok=True)
    (RES / "values" / "ic_launcher_background.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<resources>\n"
        '    <color name="ic_launcher_background">#FFFFFF</color>\n'
        "</resources>\n"
    )
    adaptive_dir = RES / "mipmap-anydpi-v26"
    adaptive_dir.mkdir(parents=True, exist_ok=True)
    (adaptive_dir / "ic_launcher.xml").write_text(ADAPTIVE_XML)


def configure() -> str:
    root = _parse()
    _ensure_label(root)
    _ensure_permissions(root)
    ET.indent(root, space="    ")
    MANIFEST.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        + ET.tostring(root, encoding="unicode")
        + "\n"
    )
    _write_icons()
    # Re-parse: a malformed file must fail here, not inside Gradle.
    ET.parse(MANIFEST)
    return (
        f"manifest hardened: label={APP_LABEL}, "
        f"{len(PERMISSIONS)} permissions, launcher icons rebuilt"
    )


if __name__ == "__main__":
    print(configure())
    sys.exit(0)
