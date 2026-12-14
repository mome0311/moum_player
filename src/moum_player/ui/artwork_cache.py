"""Album-art cache for the UI (adapted from moum deck's ui/artwork_cache.py, same author).

- Loading runs on a 2-thread pool; `ready(path)` fires on the GUI thread when a cover becomes
  available, so views just repaint the rows / cells that are on screen.
- Memory: decoded thumbnails (THUMB_PX) in an LRU; finished rounded / circular pixmaps per
  (path, size, shape, device pixel ratio) in a second LRU.
- Disk: `<player app data>/artwork_cache/<hash>.jpg` (and `.none` for "no cover"), keyed by
  path + mtime + size, so a large library is read once. Never written next to the music.
- No cover: a placeholder - one of the README's eight colours + the initials (`placeholder()`).
"""
from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPixmap

from . import theme

THUMB_PX = 384          # album detail shows 232 px; x OS scale x display size stays close to this
MAX_IMAGES = 800
MAX_PIXMAPS = 1500


def _clip(rect: QRectF, radius: float, circle: bool) -> QPainterPath:
    path = QPainterPath()
    if circle:
        path.addEllipse(rect)
    else:
        path.addRoundedRect(rect, radius, radius)
    return path


class ArtworkCache(QObject):
    ready = Signal(str)            # path whose cover finished loading (GUI thread)
    _loaded = Signal(str, object)  # worker -> GUI thread: (path, QImage | None)

    def __init__(self, cache_dir: Path | None = None, loader=None):
        super().__init__()
        if cache_dir is None:
            from .. import paths

            cache_dir = paths.app_data_dir() / "artwork_cache"
        self.cache_dir = Path(cache_dir)
        if loader is None:
            from ..library.artwork import find_artwork

            loader = find_artwork
        self._find = loader
        self._images: OrderedDict[str, QImage | None] = OrderedDict()
        self._pixmaps: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._placeholders: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._pending: set[str] = set()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="artwork")
        self._loaded.connect(self._on_loaded)
        self.enabled = True

    # ---- public API (GUI thread) -----------------------------------------------------
    def image(self, path: str | None) -> QImage | None:
        """The cover if already loaded; otherwise None (and a load is started)."""
        if not path or not self.enabled:
            return None
        key = str(path)
        if key in self._images:
            self._images.move_to_end(key)
            return self._images[key]
        if key not in self._pending:
            self._pending.add(key)
            try:
                self._pool.submit(self._load, key)
            except RuntimeError:            # pool shut down (closing)
                self._pending.discard(key)
        return None

    def known(self, path: str) -> bool:
        return str(path) in self._images

    def pixmap(self, path: str | None, size: int, radius: float = 0.0, circle: bool = False,
               dpr: float = 1.0) -> QPixmap | None:
        """Square-cropped cover at `size` logical px with rounded corners (or a circle); None
        while loading or when the file has no cover."""
        img = self.image(path)
        if img is None or img.isNull():
            return None
        pkey = (str(path), size, round(radius, 2), circle, round(dpr, 3))
        pm = self._pixmaps.get(pkey)
        if pm is not None:
            self._pixmaps.move_to_end(pkey)
            return pm
        px = max(1, int(round(size * dpr)))
        scaled = img.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                            Qt.TransformationMode.SmoothTransformation)
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setClipPath(_clip(QRectF(0, 0, px, px), radius * dpr, circle))
        p.drawImage(QRectF(0, 0, px, px), scaled,
                    QRectF((scaled.width() - px) / 2, (scaled.height() - px) / 2, px, px))
        p.end()
        pm.setDevicePixelRatio(dpr)
        self._pixmaps[pkey] = pm
        while len(self._pixmaps) > MAX_PIXMAPS:
            self._pixmaps.popitem(last=False)
        return pm

    def placeholder(self, name: str, size: int, radius: float = 0.0, circle: bool = False, dpr: float = 1.0,
                    font_px: float = 13, corner: bool = False, pad: float = 0.0, color: str | None = None,
                    text_alpha: float = 0.9) -> QPixmap:
        """The README's placeholder: one colour + the initials (centred, or bottom-left with
        `corner` like the big album covers). `font_px` / `pad` are already-scaled logical px."""
        col = color or theme.art_color(name)
        key = (name, size, round(radius, 2), circle, round(dpr, 3), font_px, corner, pad, col, text_alpha)
        pm = self._placeholders.get(key)
        if pm is not None:
            self._placeholders.move_to_end(key)
            return pm
        px = max(1, int(round(size * dpr)))
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        r = QRectF(0, 0, size, size)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(col))
        if circle:
            p.drawEllipse(r)
        else:
            p.drawRoundedRect(r, radius, radius)
        text = theme.initials(name)
        if text:
            f = theme.font(font_px, 800, -0.02 if font_px >= 20 else 0.0, scaled=False)
            p.setFont(f)
            c = QColor(255, 255, 255)
            c.setAlphaF(text_alpha)
            p.setPen(c)
            if corner:
                p.drawText(r.adjusted(pad, pad, -pad, -pad),
                           int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom), text)
            else:
                p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), text)
        p.end()
        self._placeholders[key] = pm
        while len(self._placeholders) > MAX_PIXMAPS:
            self._placeholders.popitem(last=False)
        return pm

    def clear_memory(self) -> None:
        self._pixmaps.clear()
        self._placeholders.clear()

    def shutdown(self) -> None:
        """Stop accepting loads, drop the queued ones and WAIT for the (at most two) running ones.
        Workers emit `_loaded` on this QObject, so the object must not be destroyed (tests: reset();
        app: quit) while one is still running - that was an access violation at teardown."""
        self.enabled = False
        self._pool.shutdown(wait=True, cancel_futures=True)
        self._pending.clear()

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Tests / screenshots: block until queued loads finished (their results still arrive
        through the event loop)."""
        import time

        end = time.monotonic() + timeout
        while self._pending and time.monotonic() < end:
            from PySide6.QtCore import QCoreApplication

            QCoreApplication.processEvents()
            time.sleep(0.005)
        return not self._pending

    # ---- worker -------------------------------------------------------------------------
    def _disk_key(self, path: str) -> str | None:
        try:
            st = Path(path).stat()
        except OSError:
            return None
        return hashlib.sha1(f"{path}|{st.st_mtime_ns}|{st.st_size}|{THUMB_PX}".encode("utf-8")).hexdigest()

    def _load(self, path: str) -> None:
        img = None
        try:
            key = self._disk_key(path)
            if key is None:
                self._emit_loaded(path, None)
                return
            jpg = self.cache_dir / f"{key}.jpg"
            none_marker = self.cache_dir / f"{key}.none"
            if jpg.exists():
                img = QImage(str(jpg))
            elif not none_marker.exists():
                data = self._find(path)
                if data:
                    raw = QImage.fromData(data)
                    if not raw.isNull():
                        img = raw.scaled(THUMB_PX, THUMB_PX, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                         Qt.TransformationMode.SmoothTransformation)
                        if img.hasAlphaChannel():
                            img = img.convertToFormat(QImage.Format.Format_RGB32)
                with self._lock:
                    try:
                        self.cache_dir.mkdir(parents=True, exist_ok=True)
                        if img is not None:
                            img.save(str(jpg), "JPG", 88)
                        else:
                            none_marker.touch()
                    except OSError:
                        pass  # the cache is an optimisation only
        except Exception:  # noqa: BLE001 - a broken cover must never break the UI
            img = None
        self._emit_loaded(path, img if img is not None and not img.isNull() else None)

    def _emit_loaded(self, path: str, img) -> None:
        if not self.enabled:                # shut down: nobody is listening any more
            return
        try:
            self._loaded.emit(path, img)
        except RuntimeError:                # the C++ object is already gone
            pass

    def _on_loaded(self, path: str, img) -> None:
        if not self.enabled:
            return
        self._pending.discard(path)
        self._images[path] = img
        while len(self._images) > MAX_IMAGES:
            self._images.popitem(last=False)
        if img is not None:
            self.ready.emit(path)


_instance: ArtworkCache | None = None


def artwork_cache() -> ArtworkCache:
    global _instance
    if _instance is None or not _instance.enabled:
        _instance = ArtworkCache()
    return _instance


def reset() -> None:
    """Drop the shared cache (tests: each test has its own app data folder)."""
    global _instance
    if _instance is not None:
        _instance.shutdown()
    _instance = None

