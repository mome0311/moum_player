"""Always-on start-up timing log: one JSON line per launch in `startup_log.jsonl` (app data folder,
the last 30 launches). Meant to be sent to us when start-up feels slow (Help > Copy last startup timings).

Only numbers and versions are recorded - never a file path or a name. Every function swallows its own
errors: this log is never a reason for the player not to start. Times are milliseconds since this
module was imported (the first thing main.py does; the interpreter's own start is not included).
"""
from __future__ import annotations

import json
import logging
import sys
import time

from . import paths

logger = logging.getLogger(__name__)

FILE_NAME = "startup_log.jsonl"
KEEP = 30

_T0 = time.monotonic()
_START_WALL = time.time()
_marks: dict[str, float] = {}
_info: dict = {}
_flushed = False
_watched = None


def reset() -> None:
    """Forget this launch's marks (tests)."""
    global _T0, _START_WALL, _flushed, _watched
    _T0, _START_WALL, _flushed, _watched = time.monotonic(), time.time(), False, None
    _marks.clear()
    _info.clear()


def log_path():
    return paths.app_data_dir() / FILE_NAME


def mark(name: str) -> None:
    """Note that `name` happened now (the first time only). After the line was written, a late mark
    (background jobs) rewrites it."""
    try:
        if name in _marks:
            return
        _marks[name] = round((time.monotonic() - _T0) * 1000, 1)
        if _flushed:
            flush()
    except Exception:  # noqa: BLE001
        pass


def info(**kw) -> None:
    """Counts / flags for this launch (ints, bools, short strings only)."""
    try:
        if not _flushed:                                   # fixed at the first write: the launch's own numbers
            _info.update(kw)
    except Exception:  # noqa: BLE001
        pass


def _versions() -> dict:
    v = {"python": sys.version.split()[0]}
    try:
        import PySide6
        from PySide6 import QtCore

        v["pyside6"] = PySide6.__version__
        v["qt"] = QtCore.qVersion()
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import __version__

        v["app"] = __version__
    except Exception:  # noqa: BLE001
        pass
    v["platform"] = sys.platform
    return v


def record() -> dict:
    return {"id": int(_START_WALL * 1000),
            "started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(_START_WALL)),
            "versions": _versions(), "info": dict(_info), "marks_ms": dict(_marks)}


def _read_lines() -> list[str]:
    try:
        return [ln for ln in log_path().read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError:
        return []


def flush() -> None:
    """Write (or rewrite) this launch's line; keep the last KEEP launches."""
    global _flushed
    try:
        rec = record()
        lines = []
        for ln in _read_lines():
            try:
                if json.loads(ln).get("id") == rec["id"]:
                    continue
            except ValueError:
                continue                                  # a damaged line is dropped
            lines.append(ln)
        lines.append(json.dumps(rec, ensure_ascii=True, separators=(",", ":")))
        p = log_path()
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text("\n".join(lines[-KEEP:]) + "\n", encoding="utf-8")
        tmp.replace(p)
        _flushed = True
    except Exception:  # noqa: BLE001
        logger.debug("startup log not written", exc_info=True)


def last_launch() -> dict | None:
    """The newest launch in the file (None when there is none)."""
    try:
        for ln in reversed(_read_lines()):
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if isinstance(d, dict):
                return d
    except Exception:  # noqa: BLE001
        pass
    return None


def summary(rec: dict | None) -> str:
    """A readable text of one launch (for the clipboard)."""
    if not rec:
        return "No startup timings recorded yet."
    try:
        out = [f"moum player startup {rec.get('started', '')}"]
        v = rec.get("versions", {})
        out.append("  " + ", ".join(f"{k} {x}" for k, x in v.items()))
        i = rec.get("info", {})
        if i:
            out.append("  " + ", ".join(f"{k}={x}" for k, x in i.items()))
        out.append("  total ms   +step ms   phase")
        prev = 0.0
        for name, t in sorted(rec.get("marks_ms", {}).items(), key=lambda kv: kv[1]):
            out.append(f"  {t:8.0f}   {t - prev:8.0f}   {name}")
            prev = t
        return "\n".join(out)
    except Exception:  # noqa: BLE001
        return "Startup timings could not be read."


class _PaintWatcher:
    """Marks the first real paint of the window, then the first idle moment after it, and writes the line."""

    def __new__(cls, widget):
        from PySide6.QtCore import QEvent, QObject, QTimer

        class W(QObject):
            def eventFilter(self, obj, ev):                # noqa: N802
                if ev.type() == QEvent.Type.Paint and obj.window().isVisible():
                    obj.removeEventFilter(self)
                    mark("first_paint")
                    QTimer.singleShot(0, _idle)
                return False

        w = W(widget)
        widget.installEventFilter(w)
        return w


def _idle() -> None:
    mark("first_idle")
    flush()


def watch_first_paint(widget) -> None:
    """Call when the main window is shown. A fallback timer writes the line even if no paint is seen."""
    try:
        from PySide6.QtCore import QTimer

        if "first_paint" in _marks:
            return
        mark("window_shown")
        global _watched
        _watched = (widget, _PaintWatcher(widget))
        QTimer.singleShot(4000, flush_once)
    except Exception:  # noqa: BLE001
        pass


def flush_once() -> None:
    """Write the line if it was not written yet; a paint seen after this is not 'the first paint' any more."""
    global _watched
    try:
        if _watched is not None:
            _watched[0].removeEventFilter(_watched[1])
            _watched = None
    except Exception:  # noqa: BLE001
        pass
    if not _flushed:
        flush()
