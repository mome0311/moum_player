"""Regenerate the packaged brand assets in src/moum_player/ui/assets/ from the delivered design files.

    venv\\Scripts\\python.exe _tools\\build_brand_assets.py

Inputs  (never modified): _design/logo/moum player_logo_v001.svg, _design/splash/splash_dark.svg
Outputs: logo_mark.svg, splash_art.png (560x340), splash_art@2x.png (1120x680), app_icon.ico
         (16/24/32/48/64/128/256, PNG-in-ICO), app_icon_256.png.
The splash is rendered from the "artwork" layer only (the "live" layer is drawn by the app), with the bundled
Inter Tight fonts loaded so the wordmark is exact.
"""
from __future__ import annotations

import os
import re
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

LOGO = ROOT / "_design" / "logo" / "moum player_logo_v001.svg"
SPLASH = ROOT / "_design" / "splash" / "splash_dark.svg"
OUT = ROOT / "src" / "moum_player" / "ui" / "assets"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _render(svg: bytes, w: int, h: int, transparent: bool = True) -> QImage:
    r = QSvgRenderer(QByteArray(svg))
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent if transparent else QColor("#161514"))
    p = QPainter(img)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                     | QPainter.RenderHint.SmoothPixmapTransform)
    r.render(p, QRectF(0, 0, w, h))
    p.end()
    return img


def build_logo_mark() -> str:
    src = _read(LOGO)
    paths = re.search(r'<g id="icon">(.*)</g>\s*</svg>', src, re.S).group(1)
    r = QSvgRenderer(QByteArray(src.encode("utf-8")))
    b = r.boundsOnElement("icon")
    side = max(b.width(), b.height())
    x, y = b.center().x() - side / 2, b.center().y() - side / 2
    svg = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x:.2f} {y:.2f} {side:.2f} {side:.2f}">\n'
           f'<g>{paths}</g>\n</svg>\n')
    (OUT / "logo_mark.svg").write_text(svg, encoding="utf-8", newline="\n")
    return svg


def build_splash(family: str) -> None:
    src = _read(SPLASH)
    i = src.index('<g id="live"')
    art = src[:i] + "</svg>\n"
    art = re.sub(r"font-family:'InterTight-ExtraBold', 'Inter Tight';", f"font-family:'{family}';", art)
    art = art.replace('width="100%" height="100%"', 'width="560" height="340"', 1)
    for scale, name in ((1, "splash_art.png"), (2, "splash_art@2x.png")):
        img = _render(art.encode("utf-8"), 560 * scale, 340 * scale, transparent=False)
        if not img.convertedTo(QImage.Format.Format_ARGB32).save(str(OUT / name), "PNG"):
            raise SystemExit(f"cannot write {name}")


def build_icons(mark_svg: str) -> None:
    pngs = []
    for s in ICON_SIZES:
        img = _render(mark_svg.encode("utf-8"), s, s)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.convertedTo(QImage.Format.Format_ARGB32).save(buf, "PNG")
        pngs.append((s, bytes(buf.data())))
        if s == 256:
            img.convertedTo(QImage.Format.Format_ARGB32).save(str(OUT / "app_icon_256.png"), "PNG")
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, data = b"", b""
    for s, png in pngs:
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    (OUT / "app_icon.ico").write_bytes(head + entries + data)


def main() -> None:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841
    from moum_player.ui import theme

    family = theme.load_fonts()
    OUT.mkdir(parents=True, exist_ok=True)
    mark = build_logo_mark()
    build_splash(family)
    build_icons(mark)
    print("written to", OUT)


if __name__ == "__main__":
    main()
