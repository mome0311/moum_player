"""Images the user picked as a purchase source's icon: checked, then copied into moum player's own folder
(<app data>/source_icons/<sha256 prefix>.<ext>) so the icon does not depend on where the original is.

PNG / JPEG / SVG / ICO up to MAX_BYTES. The check opens the file with Qt (so a renamed text file is refused)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from . import purchase_sources as psrc

MAX_BYTES = 2 * 1024 * 1024
MAX_MB = 2
EXTENSIONS = {".png": "png", ".jpg": "jpg", ".jpeg": "jpg", ".svg": "svg", ".ico": "ico"}
FILE_FILTER = "*.png *.jpg *.jpeg *.svg *.ico"


class IconError(Exception):
    """`code`: icon_type (not PNG / JPEG / SVG / ICO), icon_big (over MAX_BYTES), icon_bad (unreadable)."""

    def __init__(self, code: str, msg: str = ""):
        super().__init__(msg or code)
        self.code = code


def _readable(ext: str, data: bytes) -> bool:
    from PySide6.QtCore import QByteArray, QBuffer, QIODevice
    from PySide6.QtGui import QImageReader

    if ext == "svg":
        from PySide6.QtSvg import QSvgRenderer

        r = QSvgRenderer(QByteArray(data))
        return r.isValid() and not r.defaultSize().isEmpty()
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    rd = QImageReader(buf)
    img = rd.read()
    return not img.isNull()


def read_icon_image(path) -> tuple[bytes, str]:
    """(bytes, extension) of an acceptable image file; IconError says why not."""
    p = Path(path)
    ext = EXTENSIONS.get(p.suffix.lower())
    if ext is None:
        raise IconError("icon_type")
    try:
        if p.stat().st_size > MAX_BYTES:
            raise IconError("icon_big")
        data = p.read_bytes()
    except OSError as exc:
        raise IconError("icon_bad", str(exc)) from exc
    if not _readable(ext, data):
        raise IconError("icon_bad")
    return data, ext


def store_icon(icon_dir: Path, data: bytes, ext: str) -> str:
    """Write the image into `icon_dir` (named after its content, so the same image is stored once) and return
    the icon value "file:<name>"."""
    name = f"{hashlib.sha256(data).hexdigest()[:16]}.{ext}"
    try:
        icon_dir.mkdir(parents=True, exist_ok=True)
        target = icon_dir / name
        if not target.exists():
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, target)
    except OSError as exc:
        raise IconError("icon_bad", str(exc)) from exc
    return psrc.FILE_PREFIX + name


def delete_icon_file(icon_dir: Path, value: str | None) -> bool:
    """Remove the copied image of a "file:<name>" value (a well-formed name only); True when a file went."""
    if not value or not value.startswith(psrc.FILE_PREFIX):
        return False
    name = value[len(psrc.FILE_PREFIX):]
    if not psrc.FILE_NAME_RE.fullmatch(name):
        return False
    try:
        (icon_dir / name).unlink()
        return True
    except OSError:
        return False
