"""Export library (File › Export library…, Ctrl E): the mock-up's setup / running / done screens, now
doing the work. FORMAT picks what is written:

  moum deck USB        music + artwork + the drive's own moum deck library (.moum_deck/library.db) on a
                       drive or folder - library/export_deck_usb.py (PURPOSE presets DJ USB / Backup /
                       Another PC, INCLUDE, SONGS, SYNC add / mirror, FOLDERS, SUMMARY with real
                       New / Changed / Unchanged counts)
  moum deck on this PC moum player's edits written into this PC's moum deck library - a preview of every
                       change, a confirmation, a backup first, refused while moum deck is open
                       (library/deck_sync.py)
  rekordbox XML        a DJ_PLAYLISTS file for rekordbox (Preferences › Advanced › rekordbox xml)
  Traktor NML          a collection .nml for Traktor (Import Collection)

1080 wide (max 820 high), --ground, radius 28, padding 26/28/24, gap 18. The work runs on a worker
thread (progress, Cancel); closing the panel while it runs cancels it first."""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPen
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from ..audio.sources import OGG_EXTENSIONS, is_opus
from . import theme
from .i18n import tr, trn
from .theme import px, pxf, qc
from .widgets import CheckBox, FitScroll, Heading, PillButton, ProgressBar, Segmented, Text, Tile, _Button, breakable, elide, painter

logger = logging.getLogger(__name__)


def _ext(path: str) -> str:
    """The file type as the export sees it: an Ogg file whose content is Opus counts as .opus, whatever its name."""
    ext = os.path.splitext(path or "")[1].lower()
    return ".opus" if ext in (".ogg", ".oga") and is_opus(path) else ext

PRESETS = {
    "dj": ("DJ USB", "Music, artwork, playlists and analysis, laid out the way moum deck reads a USB.",
           {"music": True, "art": True, "pls": True, "ana": True, "edits": True, "db": False}, "add", "deck"),
    "backup": ("Backup", "Everything, including the library database and settings, as an exact copy.",
               {"music": True, "art": True, "pls": True, "ana": True, "edits": True, "db": True}, "mirror", "keep"),
    "pc": ("Another PC", "Your folder layout plus a copy of moum player's database and settings. Paths inside "
                         "that copy are this PC's: moum player does not rewrite them for the other PC.",
           {"music": True, "art": True, "pls": True, "ana": True, "edits": True, "db": True}, "mirror", "keep"),
}
INCL = (("music", "Music files", "FLAC, MP3, M4A, WAV, AIFF, OGG"), ("art", "Artwork", "Album covers"),
        ("pls", "Playlists", "From moum deck"), ("ana", "moum deck analysis", "BPM, key, cues, beat grid"),
        ("edits", "Library edits", "Properties and sources changed here"),
        ("db", "Library database & settings", "Needed to open the library on another PC"))
FILE_INCL = ("pls", "ana", "edits")              # rekordbox / Traktor: the files stay where they are
FORMATS = (("deck", "moum deck USB"), ("deck_pc", "moum deck on this PC"), ("rekordbox", "rekordbox XML"),
           ("traktor", "Traktor NML"))
FILE_NAMES = {"rekordbox": "rekordbox.xml", "traktor": "moum_player_collection.nml"}
MB_PER_SEC = 0.11            # the mock-up's estimate (about 900 kbit/s, FLAC-like) before a destination is known
COPY_MB_S = 30.0             # for "Time": a USB 3 stick / external drive, roughly
PREVIEW_ROWS = 200


def gb_text(v: float) -> str:
    if v >= 100:
        return f"{round(v):,} GB"
    if v >= 1:
        return f"{v:.1f} GB"
    return f"{max(1, round(v * 1024))} MB"


def label(text: str) -> Text:
    return Text(tr(text), 11, 700, "MUTE", spacing_em=0.06)


def note(text: str, size: float = 12, weight: int = 500, color: str = "MUTE", wrap: bool = True) -> QLabel:
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)     # never HTML (review S8)
    lab.setWordWrap(wrap)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {theme.PALETTES[theme.current_name()][color]}; background: transparent;")
    return lab


def time_text(sec: float) -> str:
    if sec < 60:
        return tr("under a minute")
    m = round(sec / 60)
    return tr("about {n} min", n=m) if m < 90 else tr("about {n} h", n=f"{m / 60:.1f}")


def eject_message(state: str, name: str = "") -> str:
    """What to tell the user when the drive was not ejected ("" for ejected; an empty or failed state gets the neutral text)."""
    if state == "written":
        return tr("Everything is written to {name}. Use Safely Remove Hardware before unplugging it.", name=name)
    if state == "denied":
        return tr("The drive could not be ejected because Windows did not allow it. Use Safely Remove Hardware "
                  "before unplugging it.")
    if state == "in_use":
        return tr("The drive could not be ejected. Another app may be using it.")
    if state in ("failed", ""):
        return tr("The drive could not be ejected. Use Safely Remove Hardware before unplugging it.")
    return ""


def pick_dest(drives: list[dict], want: str) -> str:
    """The DESTINATION card Settings > Export > Default destination stands for: "usb" the first USB stick / SD card
    (a removable drive), "hdd" the first external drive (a disk on the USB bus, else any other drive that is not the
    system drive), "folder" the Choose folder card. When this PC has no such drive: the first drive that may be
    written to, else the folder card."""
    def ok(d):
        return bool(d.get("cap")) and d.get("kind") != "System drive"

    def bus(d):
        return d.get("bus", "")
    pools = {"usb": [d for d in drives if ok(d) and bus(d) == "removable"],
             "hdd": [d for d in drives if ok(d) and bus(d) == "usb"]
             + [d for d in drives if ok(d) and bus(d) not in ("removable", "usb")],
             "folder": [d for d in drives if d["id"] == "folder"]}
    for d in pools.get(want, []):
        return d["id"]
    for d in drives:
        if ok(d):
            return d["id"]
    return "folder" if any(d["id"] == "folder" for d in drives) else (drives[0]["id"] if drives else "folder")


def _run_shape_ok(run: dict) -> bool:
    """A hand-edited settings.json must not break the menu: every field has the type it is read as."""
    def strs(v):
        return isinstance(v, list) and all(isinstance(x, str) for x in v)
    return (all(isinstance(run.get(k, ""), str) for k in ("dest", "folder", "file", "preset", "mode", "layout", "dest_name"))
            and run.get("scope", "all") in ("all", "pls", "src", "sel")
            and isinstance(run.get("incl", {}), dict) and strs(run.get("pls", [])) and strs(run.get("srcs", []))
            and all(isinstance(run.get(k, True), bool) for k in ("verify", "eject", "comment")))


def again_problem(run: dict, drives: list[dict]) -> str:
    """File > Export again…: why the last export cannot simply be repeated ("" = it can)."""
    if not isinstance(run, dict) or run.get("format") not in dict(FORMATS) or not _run_shape_ok(run):
        return tr("There is no earlier export to repeat yet. Use Export library… the first time.")
    f = run["format"]
    if run.get("scope") == "sel":
        return tr("The last export was of selected songs. Use Export library… to choose them again.")
    if f == "deck":
        if run.get("dest") == "folder":
            if not run.get("folder") or not os.path.isdir(run["folder"]):
                return tr("The folder of the last export is not available any more. Use Export library… to choose another.")
        elif run.get("dest") not in {d["id"] for d in drives}:
            return tr("The drive of the last export is not connected. Connect it, or use Export library… to choose another.")
    elif f in FILE_NAMES:
        path = run.get("file") or ""
        if not path or not os.path.isdir(os.path.dirname(path) or "."):
            return tr("The folder of the last export is not available any more. Use Export library… to choose another.")
    return ""


@dataclass
class ExportContext:
    """What the panel needs from the main window (all read when the panel opens)."""
    tracks: list = field(default_factory=list)            # library.models.Track, as shown (overrides applied)
    playlists: list = field(default_factory=list)         # moum deck's playlists (library.models.Playlist)
    selection: list = field(default_factory=list)         # the songs selected in the list
    deck_db: Path | None = None
    roots: list[str] = field(default_factory=list)        # library folders (FOLDERS: Same as library)
    player_files: list[str] = field(default_factory=list)  # player.db, settings.json (Library database & settings)
    artwork_dir: str = ""
    before_deck_write: Callable[[], None] | None = None   # the player lets go of deck's database
    after_deck_write: Callable[[], None] | None = None    # ... and reads it again
    moves: list = field(default_factory=list)             # [(old path, new path)] files relinked in the player
    moves_done: Callable[[list[str]], None] | None = None  # old paths whose deck row is re-pointed / not in deck
    remember: Callable[[str, str], None] | None = None    # (key, value) -> settings ("export_last")
    recall: Callable[[str], str] | None = None
    remember_run: Callable[[dict], None] | None = None    # (what this export was) -> settings "export_last_run"
    last_run: dict = field(default_factory=dict)          # the last export that finished (File > Export again)
    choose_dir: Callable[[str], str] | None = None        # dialogs (tests replace them)
    choose_file: Callable[[str, str], str] | None = None
    reveal: Callable[[str], object] | None = None
    eject: Callable[[str], str | bool] | None = None      # (drive root) -> ejected / written / in_use / denied / failed (True = ejected); a worker thread calls it
    toast: Callable[[str], None] | None = None            # a message in the main window (an eject that failed)
    defaults: dict = field(default_factory=dict)          # Settings > Export: dest / purpose / verify / eject


class Card(_Button):
    """Selectable card (radius 18): selected = --paper + 2 px --acc inside, else --raised."""

    def __init__(self, title: str, sub: str = "", desc: str = "", bar: float | None = None, foot=("", "")):
        super().__init__()
        self.setCheckable(True)
        self.title, self.sub, self.desc, self.bar, self.foot = title, sub, desc, bar, foot
        self.setAccessibleName(title)
        self.setAccessibleDescription(" · ".join(x for x in (sub, desc, *foot) if x))
        self.toggled.connect(lambda _on: self.update())
        self._desc = note(desc, 12) if desc else None
        if self._desc is not None:
            self._desc.setParent(self)
            self._desc.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def _layout_h(self, w: int) -> int:
        y = pxf(14)
        y += theme.font(15, 800).pixelSize() * 1.25
        if self.desc:
            y += pxf(4) + self._desc.heightForWidth(int(w - pxf(28)))
        if self.sub:
            y += pxf(6) + theme.font(12, 500).pixelSize() * 1.3
        if self.bar is not None:
            y += pxf(8) + pxf(5)
        if any(self.foot):
            y += pxf(6) + theme.font(11, 600).pixelSize() * 1.3
        return int(y + pxf(14 if not self.desc else 12))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._layout_h(w)

    def sizeHint(self):
        return QSize(px(200), self._layout_h(px(200)))

    def resizeEvent(self, e):
        if self._desc is not None:
            y = int(pxf(14) + theme.font(15, 800).pixelSize() * 1.25 + pxf(4))
            w = int(self.width() - pxf(28))
            self._desc.setGeometry(px(14), y, w, self._desc.heightForWidth(w))

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        on = self.isChecked()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("PAPER" if on else ("WELL" if self.hovered() and not on else "RAISED")))
        p.drawRoundedRect(r, pxf(18), pxf(18))
        if on:
            w = pxf(2)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qc("ACC"), w))
            p.drawRoundedRect(r.adjusted(w / 2, w / 2, -w / 2, -w / 2), pxf(18) - w / 2, pxf(18) - w / 2)
        x, y, w = pxf(14), pxf(14), r.width() - pxf(28)
        f = theme.font(15, 800)
        p.setFont(f)
        p.setPen(qc("INK"))
        h = f.pixelSize() * 1.25
        p.drawText(QRectF(x, y, w, h), int(Qt.AlignmentFlag.AlignVCenter), elide(self.title, f, w))
        y += h
        if self.desc:
            y += pxf(4) + self._desc.height()
        if self.sub:
            y += pxf(6)
            f = theme.font(12, 500)
            p.setFont(f)
            p.setPen(qc("MUTE"))
            h = f.pixelSize() * 1.3
            p.drawText(QRectF(x, y, w, h), int(Qt.AlignmentFlag.AlignVCenter), elide(self.sub, f, w))
            y += h
        if self.bar is not None:
            y += pxf(8)
            bh = pxf(5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("WELL"))
            p.drawRoundedRect(QRectF(x, y, w, bh), bh / 2, bh / 2)
            p.setBrush(qc("INK"))
            p.drawRoundedRect(QRectF(x, y, max(bh, w * self.bar), bh), bh / 2, bh / 2)
            y += bh
        if any(self.foot):
            y += pxf(6)
            f = theme.font(11, 600)
            p.setFont(f)
            p.setPen(qc("MUTE"))
            h = f.pixelSize() * 1.3
            right = self.foot[1]
            rw = p.fontMetrics().horizontalAdvance(right) + 2 if right else 0
            p.drawText(QRectF(x, y, w - rw - pxf(8), h), int(Qt.AlignmentFlag.AlignVCenter),
                       elide(self.foot[0], f, w - rw - pxf(8)))
            if right:
                p.drawText(QRectF(x + w - rw, y, rw, h), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                           right)
        self._focus_ring(p, _rounded(r, pxf(18)))


def _rounded(r: QRectF, rad: float):
    from PySide6.QtGui import QPainterPath

    path = QPainterPath()
    path.addRoundedRect(r.adjusted(pxf(1), pxf(1), -pxf(1), -pxf(1)), rad, rad)
    return path


class InclBox(CheckBox):
    """INCLUDE item: checkbox + 14/700 label over a 12/500 --mute hint."""

    def __init__(self, text: str, hint: str):
        super().__init__(text)
        self.hint = hint
        self.setFixedHeight(px(38))
        self.setAccessibleDescription(hint)

    def sizeHint(self):
        return QSize(px(200), px(38))

    def paintEvent(self, e):
        p = painter(self)
        s, bw = pxf(18), pxf(2)
        box = QRectF(0, (self.height() - s) / 2, s, s)
        on = self.isChecked()
        p.setPen(QPen(qc("ACC" if on else "GROOVE"), bw))
        p.setBrush(qc("ACC") if on else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box.adjusted(bw / 2, bw / 2, -bw / 2, -bw / 2), pxf(5) - bw / 2, pxf(5) - bw / 2)
        if on:
            p.setFont(theme.font(11, 800))
            p.setPen(qc("ACC_INK"))
            p.drawText(box, int(Qt.AlignmentFlag.AlignCenter), "✓")
        x = s + pxf(10)
        w = self.width() - x
        f1, f2 = theme.font(14, 700), theme.font(12, 500)
        h1, h2 = f1.pixelSize() * 1.25, f2.pixelSize() * 1.3
        y = (self.height() - h1 - h2) / 2
        p.setFont(f1)
        p.setPen(qc("INK"))
        p.drawText(QRectF(x, y, w, h1), int(Qt.AlignmentFlag.AlignVCenter), elide(self.text(), f1, w))
        p.setFont(f2)
        p.setPen(qc("MUTE"))
        p.drawText(QRectF(x, y + h1, w, h2), int(Qt.AlignmentFlag.AlignVCenter), elide(self.hint, f2, w))
        if self.hasFocus() and self._kbd_focus:
            self._focus_ring(p, _rounded(box.adjusted(-pxf(3), -pxf(3), pxf(3), pxf(3)), pxf(6)))


class _Stat(QWidget):
    def __init__(self, name: str, value: str):
        super().__init__()
        self.name, self.value = name, value
        self.setFixedHeight(int(pxf(10) * 2 + theme.font(11, 700).pixelSize() * 1.3 + pxf(2)
                                + theme.font(20, 800).pixelSize() * 1.2))
        self.setAccessibleName(f"{name}: {value}")

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("RAISED"))
        p.drawRoundedRect(r, pxf(14), pxf(14))
        f1, f2 = theme.font(11, 700, 0.04), theme.font(20, 800, tnum=True)
        h1 = f1.pixelSize() * 1.3
        p.setFont(f1)
        p.setPen(qc("MUTE"))
        p.drawText(QRectF(pxf(12), pxf(10), r.width() - pxf(24), h1), int(Qt.AlignmentFlag.AlignVCenter), self.name)
        p.setFont(f2)
        p.setPen(qc("INK"))
        p.drawText(QRectF(pxf(12), pxf(10) + h1 + pxf(2), r.width() - pxf(24), f2.pixelSize() * 1.2),
                   int(Qt.AlignmentFlag.AlignVCenter), self.value)


class _CapBar(QWidget):
    """8 px capacity bar: used = ink, to add = --acc."""

    def __init__(self, used: float, add: float):
        super().__init__()
        self.used, self.add = used, add
        self.setFixedHeight(px(8))

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        rad = r.height() / 2
        from PySide6.QtGui import QPainterPath

        clip = QPainterPath()
        clip.addRoundedRect(r, rad, rad)
        p.setClipPath(clip)
        p.fillRect(r, qc("WELL"))
        uw = r.width() * self.used
        p.fillRect(QRectF(0, 0, uw, r.height()), qc("INK"))
        p.fillRect(QRectF(uw, 0, r.width() * self.add, r.height()), qc("ACC"))


class _Check(QWidget):
    """64 px --acc disc with a ✓ (done) or a ! (error)."""

    def __init__(self, mark: str = "✓", token: str = "ACC"):
        super().__init__()
        self.mark, self.token = mark, token
        self.setFixedSize(px(64), px(64))

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc(self.token))
        p.drawEllipse(QRectF(self.rect()))
        p.setFont(theme.font(28, 800))
        p.setPen(qc("ACC_INK"))
        p.drawText(QRectF(self.rect()), int(Qt.AlignmentFlag.AlignCenter), self.mark)


def _restore_scroll(sc, y: int) -> None:
    try:
        sc.verticalScrollBar().setValue(y)
    except RuntimeError:                            # the panel was rebuilt or closed meanwhile
        pass


def _clear(lay) -> None:
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif it.layout() is not None:
            _clear(it.layout())


class _Bridge(QObject):
    """Worker thread -> UI thread (queued: the object lives in the UI thread)."""
    progress = Signal(object)
    finished = Signal(object)
    plan_progress = Signal(object, int, int)       # plan key, files checked, files in all
    planned = Signal(object, object)               # plan key, the finished plan (None: the destination cannot be read)
    synced = Signal(object, object)                # moum deck on this PC: plan key, the finished deck_sync plan


class ExportPanel(QWidget):
    """drives: [{"id", "name", "kind", "fs", "cap" (GB), "free" (GB), "last"}] - the last one may be the
    "Choose folder…" card (cap 0). songs: number of songs; seconds: their total duration;
    playlists: [(name, n)]. ctx: the library and the main window's hooks (None = screens only)."""

    closed = Signal()
    exported = Signal(str)          # format, after a finished export (the main window may reload)

    def __init__(self, drives: list[dict], songs: int, seconds: float, playlists: list[tuple[str, int]], parent=None,
                 ctx: ExportContext | None = None):
        super().__init__(parent)
        self.drives, self.n, self.secs, self.playlists = drives, songs, seconds, playlists
        self.ctx = ctx
        # Settings > Export decides what the panel opens with (the setting always wins; the choices made here are
        # for this export only). Only the format, the folder and the files are remembered from the last export.
        dflt = dict(ctx.defaults) if ctx is not None else {}
        purpose = dflt.get("purpose") if dflt.get("purpose") in PRESETS else "dj"
        p = PRESETS[purpose]
        recall = (ctx.recall if ctx is not None and ctx.recall else (lambda k: ""))
        fmt = recall("format") or "deck"
        self.state = {"step": "setup", "format": fmt if fmt in dict(FORMATS) else "deck",
                      "dest": drives[0]["id"] if drives else "folder", "preset": purpose,
                      "incl": dict(p[2]), "mode": p[3], "layout": p[4], "scope": "all", "pls": {0, 1}, "srcs": set(),
                      "verify": bool(dflt.get("verify", True)), "eject": bool(dflt.get("eject", True)),
                      "prog": 0.0, "folder": recall("folder"),
                      "file_rekordbox": recall("file_rekordbox"), "file_traktor": recall("file_traktor"),
                      "comment": False, "file": "", "detail": "", "result": None, "error": "", "show_log": False}
        self.state["dest"] = pick_dest(drives, dflt.get("dest", "usb"))
        self._plan_cache: tuple | None = None
        self._sync_cache: tuple | None = None
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._bridge = _Bridge()
        self._bridge.progress.connect(self._on_progress)
        self._bridge.finished.connect(self._on_finished)
        self._bridge.plan_progress.connect(self._on_plan_progress)
        self._bridge.planned.connect(self._on_planned)
        self._bridge.synced.connect(self._on_synced)
        self._sync_run: tuple | None = None          # (key, thread) of the moum deck on this PC plan being made
        self._sync_failed: tuple | None = None       # (key, why) when that plan could not be made (review E2)
        self._plan_run: tuple | None = None          # (key, cancel Event, thread, [checked, total]) of the plan being made
        self._check_lbls: list[QLabel] = []          # the labels that show "Checking files… n/total"
        self._last_paint = 0.0
        self.setAccessibleName(tr("Export library"))
        self.setMinimumSize(px(760), px(400))
        # outer: head (pinned) / body (scrolls when the window is short) / foot (pinned); the steps fill `lay`
        # (the body) and `foot_lay` (the buttons), so Export / Cancel are never pushed out of the window
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(px(28), px(26), px(28), px(24))
        self.outer.setSpacing(px(18))
        self.lay = self.foot_lay = None
        self.export_btn: PillButton | None = None
        self.cancel_btn: PillButton | None = None
        self.done_btn: PillButton | None = None
        self.bar: ProgressBar | None = None
        self.rebuild()

    def sizeHint(self):
        lay = self.layout()
        h = lay.heightForWidth(px(1080)) if lay.hasHeightForWidth() else lay.sizeHint().height()
        return QSize(px(1080), min(px(820), max(h, lay.sizeHint().height())))

    # ---- values ------------------------------------------------------------------------------------------
    def drive(self) -> dict:
        return next((d for d in self.drives if d["id"] == self.state["dest"]), self.drives[0] if self.drives else
                    {"id": "folder", "name": tr("Choose folder…"), "kind": "Folder", "fs": "", "cap": 0, "free": 0,
                     "last": ""})

    def left_out_exts(self) -> frozenset[str]:
        """File types this export leaves out because where it goes cannot play them: moum deck and rekordbox read no
        Ogg (Vorbis / Opus), Traktor reads Ogg Vorbis but not Opus (told by the content: `_ext`). A moum deck USB
        made as a Backup or for Another PC keeps them (moum player on that PC plays them)."""
        f = self.state["format"]
        if f in ("deck_pc", "rekordbox") or (f == "deck" and self.state["preset"] == "dj"):
            return frozenset(OGG_EXTENSIONS)
        if f == "traktor":
            return frozenset({".opus"})
        return frozenset()

    def left_out(self) -> list:
        """The chosen songs `left_out_exts` keeps out of this export."""
        out = self.left_out_exts()
        return [t for t in self._chosen_all() if _ext(t.path) in out] if out else []

    def chosen_tracks(self) -> list:
        """The songs the SONGS choice stands for (the library's shown values), less the ones where the export goes
        cannot play (`left_out_exts`)."""
        out = self.left_out_exts()
        songs = self._chosen_all()
        return [t for t in songs if _ext(t.path) not in out] if out else songs

    def _chosen_all(self) -> list:
        if self.ctx is None:
            return []
        s, c = self.state, self.ctx
        if s["scope"] == "pls":
            by_id = {t.id: t for t in c.tracks}
            out, seen = [], set()
            for i in sorted(s["pls"]):
                if i < len(c.playlists):
                    for tid in c.playlists[i].track_ids:
                        if tid not in seen and tid in by_id:
                            seen.add(tid)
                            out.append(by_id[tid])
            return out
        if s["scope"] == "src":
            return [t for t in c.tracks if t.source and t.source in s["srcs"]]
        if s["scope"] == "sel":
            return list(c.selection)
        return list(c.tracks)

    def total_gb(self) -> float:
        s = self.state
        p = self.plan()
        if p is not None:
            return p.bytes_to_copy / 1024 ** 3 if s["incl"]["music"] else 0.0
        if self.ctx is not None:
            secs = sum(t.duration for t in self.chosen_tracks())
        else:
            secs = self.secs if s["scope"] == "all" else 0.0
            n = self.song_count()
            if s["scope"] != "all" and self.n:
                secs = self.secs * n / self.n
        gb = (secs * MB_PER_SEC / 1024) if s["incl"]["music"] else 0.0
        return gb + (0.05 if s["incl"]["db"] else 0.0) + (0.02 if s["incl"]["art"] else 0.0)

    def song_count(self) -> int:
        s = self.state
        if self.ctx is not None:
            return len(self.chosen_tracks())
        if s["scope"] == "all":
            return self.n
        return sum(self.playlists[i][1] for i in s["pls"] if i < len(self.playlists))

    def dest_root(self) -> str:
        """Where a moum deck USB export goes ("" = not chosen yet / not allowed)."""
        d = self.drive()
        if d["id"] == "folder":
            return self.state["folder"] or ""
        if d.get("kind") == "System drive":
            return ""
        return d["id"]

    def dest_name(self) -> str:
        f = self.state["format"]
        if f == "deck_pc":
            return tr("moum deck on this PC")
        if f in FILE_NAMES:
            path = self.state[f"file_{f}"]
            return Path(path).name if path else FILE_NAMES[f]
        d = self.drive()
        if d["id"] == "folder":
            return Path(self.state["folder"]).name if self.state["folder"] else tr("a folder")
        return d["name"]

    def _export_tracks(self, provisional: bool = True):
        from ..library.export_common import export_track

        edits = self.state["incl"]["edits"]
        return [export_track(t, edits=edits, provisional=provisional) for t in self.chosen_tracks()]

    def _plan_key(self):
        s = self.state
        root = self.dest_root()
        if s["format"] != "deck" or not root or self.ctx is None:
            return None
        return (root, s["scope"], tuple(sorted(s["pls"])), tuple(sorted(s["srcs"])), s["layout"], s["mode"],
                s["incl"]["edits"], len(self.ctx.tracks), self.left_out_exts())

    def plan(self):
        """The moum deck USB plan for the current choices, from the cache. It stats every file (slow on a USB stick
        or a network drive), so a missing plan is made on a worker thread (`plan_pending()` is True meanwhile,
        the panel shows "Checking files… n/total" and rebuilds itself when it arrives); None until then, and
        before a destination is known."""
        key = self._plan_key()
        if key is None:
            return None
        if self._plan_cache is not None and self._plan_cache[0] == key:
            return self._plan_cache[1]
        if self.state["step"] in ("setup", "again"):
            self._start_plan(key)
        return None

    def plan_pending(self) -> bool:
        """The plan for the current choices is being made (or about to be)."""
        key = self._plan_key()
        return key is not None and self._plan_run is not None and self._plan_run[0] == key

    def check_text(self) -> str:
        run = self._plan_run
        n, total = (run[3][0], run[3][1]) if run is not None else (0, 0)
        return tr("Checking files… {n}/{total}", n=f"{n:,}", total=f"{total:,}")

    def _start_plan(self, key) -> None:
        if self._plan_run is not None:
            if self._plan_run[0] == key:
                return                                   # already on it
            self._plan_run[1].set()                      # superseded: stop the old one
        from ..library import export_deck_usb as usb

        s = self.state
        tracks = self._export_tracks(provisional=False)  # in memory only: no file is touched here
        root, layout, mode, roots = key[0], s["layout"], s["mode"], list(self.ctx.roots)
        cancel, counts, bridge = threading.Event(), [0, len(tracks)], self._bridge

        def prog(done: int, total: int) -> None:
            counts[0], counts[1] = done, total
            if done % 25 == 0 or done == total:
                bridge.plan_progress.emit(key, done, total)

        def body() -> None:
            try:
                p = usb.plan(tracks, root, layout, mode, roots, progress=prog, cancel=cancel.is_set)
            except usb.Cancelled:
                return
            except Exception:  # noqa: BLE001 - the destination cannot be read: no plan (can_export says so)
                p = None
            bridge.planned.emit(key, p)
        t = threading.Thread(target=body, name="moum-export-plan", daemon=True)
        self._plan_run = (key, cancel, t, counts)
        t.start()

    def _on_plan_progress(self, key, done: int, total: int) -> None:
        if self._plan_run is None or self._plan_run[0] != key:
            return
        text = self.check_text()
        for lab in self._check_lbls:
            try:
                lab.setText(text)
            except RuntimeError:                         # widget already gone
                pass

    def _on_planned(self, key, p) -> None:
        run = self._plan_run
        if run is None or run[0] != key:
            return                                       # a stale answer
        self._plan_run = None
        self._plan_cache = (key, p)
        if self.state["step"] in ("setup", "again"):
            self.rebuild()

    def wait_plan(self, timeout: float = 30.0) -> bool:
        """Tests / screenshots: wait for the plan being made and show it."""
        from PySide6.QtCore import QCoreApplication

        run = self._plan_run
        if run is not None:
            run[2].join(timeout)
        srun = self._sync_run
        if srun is not None:
            srun[1].join(timeout)
        QCoreApplication.processEvents()
        return self._plan_run is None and self._sync_run is None

    def dest_warning(self) -> str:
        """moum deck USB: why this destination will not be found by moum deck ("" = nothing to warn about).
        deck reads a USB's store (.moum_deck/library.db) only from the drive's top folder."""
        root = self.dest_root()
        if self.state["format"] != "deck" or not root:
            return ""
        from ..library import export_deck_usb as usb

        if usb.is_drive_root(root):
            return ""
        return tr("{path} is a folder, not the top of a drive. moum deck only looks for its library at the top of a "
                  "USB or external drive, so it will not find this one. Fine for staging: copy the folder's "
                  "contents to the drive's top folder afterwards.", path=root)

    def _sync_key(self):
        s = self.state
        if self.ctx is None or self.ctx.deck_db is None:
            return None
        return (s["scope"], tuple(sorted(s["pls"])), tuple(sorted(s["srcs"])), s["comment"], len(self.ctx.tracks),
                len(self.ctx.moves))

    def sync_plan(self, wait: bool = True):
        """moum deck on this PC: what would change (read-only, cached). It reads moum deck's whole library, so
        the panel (wait=False) has it made on a worker thread and rebuilds itself when it arrives (review A9);
        None meanwhile (`sync_pending()`). The steps that act on it (wait=True) make it here if it is missing."""
        key = self._sync_key()
        if key is None:
            return None
        if self._sync_cache is not None and self._sync_cache[0] == key:
            return self._sync_cache[1]
        if not wait:
            if self._sync_failed is None or self._sync_failed[0] != key:
                self._start_sync(key)                    # a failed one is not tried again on every repaint
            return None
        from ..library import deck_sync

        s = self.state
        p = deck_sync.plan(self.ctx.deck_db, self._export_tracks(), with_comment=s["comment"],
                           moves=list(self.ctx.moves))
        self._sync_cache = (key, p)
        self._sync_run = None                            # a run in flight for it: its answer is not needed
        return p

    def sync_pending(self) -> bool:
        key = self._sync_key()
        return key is not None and self._sync_run is not None and self._sync_run[0] == key

    def _start_sync(self, key) -> None:
        if self._sync_run is not None and self._sync_run[0] == key:
            return                                       # already on it (an older run's answer is dropped)
        from ..library import deck_sync

        s = self.state
        db, tracks, comment, moves = self.ctx.deck_db, self._export_tracks(), s["comment"], list(self.ctx.moves)
        bridge = self._bridge

        def body() -> None:
            try:
                p = deck_sync.plan(db, tracks, with_comment=comment, moves=moves)
            except Exception as exc:  # noqa: BLE001 - shown on the panel instead of "Reading…" forever (E2)
                logger.warning("moum deck plan failed", exc_info=True)
                p = str(exc) or type(exc).__name__
            bridge.synced.emit(key, p)
        t = threading.Thread(target=body, name="moum-export-sync-plan", daemon=True)
        self._sync_run = (key, t)
        t.start()

    def _on_synced(self, key, p) -> None:
        run = self._sync_run
        if run is None or run[0] != key:
            return                                       # a stale answer
        self._sync_run = None
        if isinstance(p, str):                           # the plan could not be made: say why (E2)
            self._sync_failed = (key, p)
        else:
            self._sync_cache = (key, p)
        if self.state["step"] in ("setup", "again"):
            self.rebuild()

    def can_export(self) -> tuple[bool, str]:
        """(can start, why not)."""
        s = self.state
        if self.ctx is None:
            return False, tr("Open Export library from the main window.")
        if not self.song_count():
            return False, tr("No songs are chosen.")
        f = s["format"]
        if f == "deck":
            d = self.drive()
            if d["id"] != "folder" and d.get("kind") == "System drive":
                return False, tr("Choose a USB or external drive, or a folder.")
            if not self.dest_root():
                return False, tr("Choose a folder first.")
            p = self.plan()
            if p is None:
                if self.plan_pending():
                    return False, self.check_text()
                return False, tr("The destination could not be read.")
            if d.get("cap") and s["incl"]["music"] and p.bytes_to_copy / 1024 ** 3 > d["free"]:
                return False, tr("Not enough space on the drive.")
            return True, ""
        if f == "deck_pc":
            p = self.sync_plan(wait=False)
            if p is None and self.sync_pending():
                return False, tr("Reading moum deck's library…")
            failed = self._sync_failed
            if p is None and failed is not None and failed[0] == self._sync_key():
                return False, tr("moum deck's library could not be read: {detail}. Close moum deck, then change "
                                 "a setting here or open Export library again to try again.", detail=failed[1])
            if p is None or p.error:
                return False, (p.error if p is not None and p.error else tr("moum deck's library was not found."))
            if not p.changes and not p.relinks:
                return False, tr("moum deck already has everything shown here.")
            return True, ""
        return True, ""

    # ---- building -------------------------------------------------------------------------------------------
    def show_step(self, step: str, prog: float = 0.0) -> None:
        """setup / confirm / running / done / error (running and done without a run: a preview)."""
        self.state["step"] = step if step in ("setup", "again", "confirm", "running", "done", "error") else "setup"
        self.state["prog"] = prog
        self.rebuild()

    def set_value(self, key: str, value) -> None:
        self._sync_failed = None                         # any change tries moum deck's library again
        if key == "preset":
            p = PRESETS[value]
            self.state.update(preset=value, incl=dict(p[2]), mode=p[3], layout=p[4])
        else:
            self.state[key] = value
        if key == "format" and self.ctx is not None and self.ctx.remember:
            self.ctx.remember("format", value)
        self.rebuild()

    def rebuild(self) -> None:
        old = getattr(self, "body_scroll", None)
        keep_y = 0
        try:
            keep_y = old.verticalScrollBar().value() if old is not None else 0
        except RuntimeError:
            keep_y = 0
        same_step = getattr(self, "_built_step", None) == self.state["step"]
        self._built_step = self.state["step"]
        self.change_btn = None
        _clear(self.outer)
        self.bar = None
        self._check_lbls = []
        s = self.state
        head = QHBoxLayout()
        head.setSpacing(px(16))
        self.heading = Heading(tr("Export again") if s["step"] == "again" else tr("Export library"),
                               tr("to {name}", name=self.dest_name()), 30, 1.02, -0.025)
        head.addWidget(self.heading, 1, Qt.AlignmentFlag.AlignTop)
        sub = note(tr("USB, HDD or folder · for DJ use, backup or another PC"), 13, 600, wrap=False)
        sub.setContentsMargins(0, px(6), 0, 0)
        head.addWidget(sub, 0, Qt.AlignmentFlag.AlignTop)
        self.outer.addLayout(head)
        body = QWidget()
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(px(18))
        self.foot_lay = QVBoxLayout()
        self.foot_lay.setContentsMargins(0, 0, 0, 0)
        self.foot_lay.setSpacing(px(18))
        self.body_scroll = FitScroll(body, px(1080) - 2 * px(28), min_h=140)
        self.outer.addWidget(self.body_scroll, 1)
        self.outer.addLayout(self.foot_lay)
        getattr(self, "_" + s["step"])()
        # widgets added to a visible panel are shown by a queued call: run it now, so the size is right
        from PySide6.QtCore import QCoreApplication, QEvent

        QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall)
        self.layout().activate()
        self.updateGeometry()
        from .widgets import relayout_overlay

        relayout_overlay(self)
        if keep_y and same_step:                    # a choice in a short window must not throw the view to the top
            from PySide6.QtCore import QTimer

            sc = self.body_scroll
            QTimer.singleShot(0, lambda: _restore_scroll(sc, keep_y))

    def _seg(self, key: str, opts) -> Segmented:
        sg = Segmented(list(opts), self.state[key], track="WELL", vpad=6)
        sg.setAccessibleName(tr(key.title()))
        sg.changed.connect(lambda v, k=key: self.set_value(k, v))
        return sg

    def _setup(self) -> None:
        s = self.state
        row = QHBoxLayout()
        row.setSpacing(px(14))
        row.addWidget(label(tr("FORMAT")))
        self.format_seg = self._seg("format", FORMATS)
        row.addWidget(self.format_seg)
        row.addStretch(1)
        self.lay.addLayout(row)
        {"deck": self._setup_deck, "deck_pc": self._setup_deck_pc}.get(s["format"], self._setup_file)()

    def _songs_rows(self, g: QGridLayout, r: int) -> int:
        """SONGS: Whole library / Playlists / Sources / Selected songs (+ the chips)."""
        s = self.state
        opts = [("all", tr("Whole library")), ("pls", tr("Playlists only"))]
        if self.ctx is not None and any(t.source for t in self.ctx.tracks):
            opts.append(("src", tr("Sources")))
        if self.ctx is not None and self.ctx.selection:
            opts.append(("sel", tr("Selected · {n}", n=len(self.ctx.selection))))
        if s["scope"] not in dict(opts):
            s["scope"] = "all"
        g.addWidget(label(tr("SONGS")), r, 0)
        g.addWidget(self._seg("scope", opts), r, 1, Qt.AlignmentFlag.AlignLeft)
        r += 1
        chips_src: list[tuple] = []
        if s["scope"] == "pls":
            chips_src = [(i, f"{name} · {n}", i in s["pls"], "pls") for i, (name, n) in enumerate(self.playlists[:8])]
        elif s["scope"] == "src" and self.ctx is not None:
            from ..library.purchase_sources import source_label

            counts: dict[str, int] = {}
            for t in self.ctx.tracks:
                if t.source:
                    counts[t.source] = counts.get(t.source, 0) + 1
            chips_src = [(k, f"{source_label(k)} · {n}", k in s["srcs"], "srcs") for k, n in counts.items()]
        if chips_src:
            chips = QHBoxLayout()
            chips.setSpacing(px(6))
            for k, text, on, key in chips_src:
                b = PillButton(text, 30, (12, 12), "INK" if on else "RAISED", "PAPER" if on else "INK",
                               hover=None, size=12, weight=700, max_width=200)
                b.clicked.connect(lambda _c=False, k=k, key=key: (s[key].symmetric_difference_update({k}),
                                                                   self.rebuild()))
                chips.addWidget(b)
            chips.addStretch(1)
            g.addLayout(chips, r, 1)
            r += 1
        gone = self.left_out()
        if gone:
            app = {"rekordbox": "rekordbox", "traktor": "Traktor"}.get(s["format"], "moum deck")
            kind = "Opus" if s["format"] == "traktor" else "OGG"
            g.addWidget(note(trn("{n} {kind} song is left out: {app} cannot play them.",
                                 "{n} {kind} songs are left out: {app} cannot play them.",
                                 len(gone), kind=kind, app=app)), r, 1)
            r += 1
        return r

    # moum deck USB ------------------------------------------------------------------------------------------
    def _setup_deck(self) -> None:
        s, d = self.state, self.drive()
        grid = QHBoxLayout()
        grid.setSpacing(px(18))
        left = QVBoxLayout()
        left.setSpacing(px(18))

        box = QVBoxLayout()
        box.setSpacing(px(8))
        box.addWidget(label(tr("DESTINATION")))
        row = QHBoxLayout()
        row.setSpacing(px(10))
        self.dest_cards = {}
        for dv in self.drives:
            cap = dv["cap"]
            if dv["id"] == "folder":
                sub = s["folder"] or tr("Any folder or network drive")
            else:
                sub = f"{tr(dv['kind'])} · {dv['fs']} · {gb_text(cap)}" if cap else tr("Any folder or network drive")
            c = Card(dv["name"] if dv["id"] != "folder" or not s["folder"] else Path(s["folder"]).name or s["folder"],
                     sub, bar=(1 - dv["free"] / cap) if cap else None,
                     foot=(tr(dv["last"]) if dv.get("last") else "", tr("{size} free", size=gb_text(dv["free"])) if cap else ""))
            c.setChecked(dv["id"] == s["dest"])
            c.clicked.connect(lambda _c=False, i=dv["id"]: self._pick_dest(i))
            row.addWidget(c, 1, Qt.AlignmentFlag.AlignTop)
            self.dest_cards[dv["id"]] = c
        box.addLayout(row)
        warn = self.dest_warning()
        if warn:
            self.dest_warn_lbl = note(warn, 12, 700, "INK")
            self.dest_warn_lbl.setAccessibleName(tr("Warning"))
            box.addWidget(self.dest_warn_lbl)
        left.addLayout(box)

        box = QVBoxLayout()
        box.setSpacing(px(8))
        box.addWidget(label(tr("PURPOSE")))
        row = QHBoxLayout()
        row.setSpacing(px(10))
        for k, (lbl, desc, *_r) in PRESETS.items():
            c = Card(tr(lbl), desc=tr(desc))
            c.setChecked(k == s["preset"])
            c.clicked.connect(lambda _c=False, k=k: self.set_value("preset", k))
            row.addWidget(c, 1)
        box.addLayout(row)
        left.addLayout(box)
        left.addLayout(self._incl_grid([k for k, _l, _h in INCL]))

        g = QGridLayout()
        g.setHorizontalSpacing(px(14))
        g.setVerticalSpacing(px(10))
        g.setColumnMinimumWidth(0, px(110))
        r = self._songs_rows(g, 0)
        g.addWidget(label(tr("SYNC")), r, 0)
        g.addWidget(self._seg("mode", [("add", tr("Add and update")), ("mirror", tr("Mirror"))]), r, 1, Qt.AlignmentFlag.AlignLeft)
        r += 1
        where = tr("the folder") if d["id"] == "folder" else d["name"]
        g.addWidget(note(tr("Songs this export put on {where} earlier and no longer chosen are removed from it. "
                            "Other files are left alone.", where=where)
                         if s["mode"] == "mirror" else
                         tr("Nothing is deleted. Files already on the drive that are not in the library are left alone.")),
                    r, 1)
        r += 1
        g.addWidget(label(tr("FOLDERS")), r, 0)
        g.addWidget(self._seg("layout", [("deck", "moum deck layout"), ("keep", "Same as library"),
                                         ("aa", "Artist › Album")]), r, 1, Qt.AlignmentFlag.AlignLeft)
        g.setColumnStretch(1, 1)
        left.addLayout(g)
        left.addStretch(1)
        grid.addLayout(left, 1)
        grid.addWidget(self._summary_deck())
        self.lay.addLayout(grid, 1)
        self._footer(tr("Only new and changed files are copied. Export again any time to bring the drive up to "
                        "date."), tr("Export"))

    def _incl_grid(self, keys: list[str]) -> QGridLayout:
        s = self.state
        g = QGridLayout()
        g.setHorizontalSpacing(px(18))
        g.setVerticalSpacing(px(8))
        g.addWidget(label(tr("INCLUDE")), 0, 0, 1, 2)
        items = [x for x in INCL if x[0] in keys]
        for i, (k, lbl, hint) in enumerate(items):
            cb = InclBox(tr(lbl), tr(hint))
            cb.setChecked(s["incl"][k])
            cb.toggled.connect(lambda on, k=k: (s["incl"].__setitem__(k, on), self.rebuild()))
            g.addWidget(cb, 1 + i // 2, i % 2)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 1)
        return g

    def _summary_deck(self) -> Tile:
        s, d = self.state, self.drive()
        tile = Tile("TILE", 22)
        tile.setFixedWidth(px(340))
        tl = QVBoxLayout(tile)
        tl.setContentsMargins(px(20), px(20), px(20), px(20))
        tl.setSpacing(px(14))
        tl.addWidget(label(tr("SUMMARY")))
        p = self.plan()
        gb, n = self.total_gb(), self.song_count()
        tl.addWidget(Heading(trn("{n:,} song", "{n:,} songs", n), gb_text(gb), 28, 1.02, -0.02))
        sg = QGridLayout()
        sg.setSpacing(px(8))
        from ..library import export_deck_usb as usb

        def v(status):
            return f"{p.count(status):,}" if p is not None else "—"
        stats = [(tr("New"), v(usb.NEW)), (tr("Changed"), v(usb.CHANGED))] + \
                ([(tr("Removed"), f"{len(p.removed):,}" if p is not None else "—")] if s["mode"] == "mirror" else []) + \
                [(tr("Unchanged"), v(usb.UNCHANGED))]
        for i, (k, val) in enumerate(stats):
            sg.addWidget(_Stat(k, val), i // 2, i % 2)
        tl.addLayout(sg)
        files = sum(1 for i in p.items if i.copies) if p is not None else n
        secs = (gb * 1024 / COPY_MB_S) if p is not None else None
        for k, val in ((tr("To copy"), f"{trn('{n:,} file', '{n:,} files', files)} · {gb_text(gb)}"),
                       (tr("Time"), time_text(secs) if secs is not None else "—")):
            rr = QHBoxLayout()
            rr.addWidget(Text(k, 13, 600, "MUTE"))
            rr.addStretch(1)
            rr.addWidget(Text(val, 13, 600, "INK", Qt.AlignmentFlag.AlignRight, tnum=True))
            tl.addLayout(rr)
        cap = d["cap"]
        if cap:
            tl.addWidget(_CapBar(1 - d["free"] / cap, min(1.0, gb / cap)))
            tl.addWidget(note(tr("{size} free after export", size=gb_text(max(0.0, d["free"] - gb))), 12, 600))
            if gb > d["free"]:
                tl.addWidget(note(tr("Not enough space on {name}. Free {need} or choose fewer songs.", name=d["name"],
                                     need=gb_text(gb - d["free"])), 12, 600, "INK"))
        if self.plan_pending():
            lab = note(self.check_text(), 12, 700, "INK")
            self._check_lbls.append(lab)
            tl.addWidget(lab)
        if d.get("kind") == "System drive":
            tl.addWidget(note(tr("Choose a USB or external drive, or a folder."), 12, 600, "INK"))
        if p is not None and p.count(usb.MISSING):
            tl.addWidget(note(tr("{n} files were not found and are skipped.", n=p.count(usb.MISSING)), 12, 600))
        if s["preset"] == "dj" and d.get("fs") == "exFAT":
            tl.addWidget(note(tr("exFAT works with moum deck on Windows and Mac.")))
        tl.addStretch(1)
        vb = CheckBox(tr("Verify files after copying"))
        vb.setChecked(s["verify"])
        vb.toggled.connect(lambda on: s.__setitem__("verify", on))
        tl.addWidget(vb)
        if d.get("eject"):
            ej = CheckBox(tr("Eject when finished"))
            ej.setChecked(s["eject"])
            ej.toggled.connect(lambda on: s.__setitem__("eject", on))
            tl.addWidget(ej)
        return tile

    def _pick_dest(self, did: str) -> None:
        if did == "folder" and self.ctx is not None and self.ctx.choose_dir is not None:
            path = self.ctx.choose_dir(self.state["folder"])
            if path:
                self.state["folder"] = path
                if self.ctx.remember:
                    self.ctx.remember("folder", path)
        self.set_value("dest", did)

    # moum deck on this PC -----------------------------------------------------------------------------------
    def _setup_deck_pc(self) -> None:
        s = self.state
        grid = QHBoxLayout()
        grid.setSpacing(px(18))
        left = QVBoxLayout()
        left.setSpacing(px(14))
        g = QGridLayout()
        g.setHorizontalSpacing(px(14))
        g.setVerticalSpacing(px(10))
        g.setColumnMinimumWidth(0, px(110))
        r = self._songs_rows(g, 0)
        g.setColumnStretch(1, 1)
        left.addLayout(g)
        p = self.sync_plan(wait=False)                    # made on a worker thread: the panel rebuilds when it is there
        cols = p is not None and p.has_columns            # moum deck 4+: album artist / label / catalog number columns
        cb = CheckBox(tr("Remove the \"[moum player] ...\" note an earlier version added to the comments") if cols else
                      tr("Also write label, catalog number, source and purchase into the comment"))
        cb.setChecked(s["comment"])
        cb.toggled.connect(lambda on: self.set_value("comment", on))
        left.addWidget(cb)
        left.addWidget(note(tr("moum player writes the title, artist, album, album artist, genre, year, track number, "
                               "label, catalog number and date added shown here into moum deck's library on this PC. "
                               "Analysis, cues and playlists are not changed; a song moved in moum player gets its new "
                               "file path in moum deck (its cues and playlists stay). Close moum deck first; a backup "
                               "of its library is made before anything is written.") if cols else
                          tr("moum player writes the title, artist, album, genre, year, track number and date "
                             "added shown here into moum deck's library on this PC. Analysis, cues and playlists "
                             "are not changed; a song moved in moum player gets its new file path in moum deck "
                             "(its cues and playlists stay). Close moum deck first; a backup of its library is "
                             "made before anything is written.")))
        left.addWidget(label(tr("CHANGES")))
        box = QPlainTextEdit()
        box.setReadOnly(True)
        box.setObjectName("bare")
        box.setFont(theme.font(12, 500))
        box.setMinimumHeight(px(160))
        box.setStyleSheet(f"QPlainTextEdit {{ background: {theme.PALETTES[theme.current_name()]['RAISED']}; "
                          f"color: {theme.PALETTES[theme.current_name()]['INK']}; border: none; border-radius: {px(14)}px; "
                          f"padding: {px(10)}px; }}")
        lines = []
        if p is not None:
            for r in p.relinks[:PREVIEW_ROWS]:
                lines.append(r.title)
                lines.append(f"    {tr('file path')}: {r.old}  →  {r.new}")
            if len(p.relinks) > PREVIEW_ROWS:
                lines.append(tr("… {n} more moved songs", n=f"{len(p.relinks) - PREVIEW_ROWS:,}"))
            for r in p.relink_skipped[:PREVIEW_ROWS]:
                lines.append(f"{r.title}\n    {tr('file path')}: " + tr("not changed ({why})", why=tr(r.reason)))
            for c in p.changes[:PREVIEW_ROWS]:
                lines.append(c.title)
                for k, (old, new) in c.fields.items():
                    lines.append(f"    {k}: {old if old not in (None, '') else '—'}  →  {new if new not in (None, '') else '—'}")
            if len(p.changes) > PREVIEW_ROWS:
                lines.append(tr("… {n} more", n=f"{len(p.changes) - PREVIEW_ROWS:,}"))
        failed = self._sync_failed if p is None and self._sync_failed is not None and \
            self._sync_failed[0] == self._sync_key() else None
        if p is None:                                     # not read yet, or could not be read (E2): no counts to show
            box.setPlainText(tr("The moum deck database could not be read: {detail}", detail=failed[1]) if failed
                             else tr("Reading moum deck's library…"))
        else:
            box.setPlainText("\n".join(lines) if lines else tr("Nothing to change."))
        self.preview_box = box
        left.addWidget(box, 1)
        grid.addLayout(left, 1)

        tile = Tile("TILE", 22)
        tile.setFixedWidth(px(340))
        tl = QVBoxLayout(tile)
        tl.setContentsMargins(px(20), px(20), px(20), px(20))
        tl.setSpacing(px(14))
        tl.addWidget(label(tr("SUMMARY")))
        nch = len(p.changes) if p is not None else 0
        nmv = len(p.relinks) if p is not None else 0
        tl.addWidget(Heading(trn("{n:,} song", "{n:,} songs", p.total) if p else "—",
                             trn("{n:,} change", "{n:,} changes", p.field_count + nmv) if p else "",
                             28, 1.02, -0.02))
        sg = QGridLayout()
        sg.setSpacing(px(8))
        dash = "—"
        for i, (k, val) in enumerate(((tr("Changed"), f"{nch:,}" if p else dash),
                                      (tr("Unchanged"), f"{p.unchanged:,}" if p else dash),
                                      (tr("Not in deck"), f"{p.not_in_deck:,}" if p else dash),
                                      (tr("Moved"), f"{nmv:,}" if p else dash))):
            sg.addWidget(_Stat(k, val), i // 2, i % 2)
        tl.addLayout(sg)
        if self.ctx is not None and self.ctx.deck_db is not None:
            tl.addWidget(note(breakable(str(self.ctx.deck_db)), 12, 500))
        if p is not None and p.error:
            tl.addWidget(note(p.error, 12, 600, "INK"))
        if p is not None and p.forgettable and self.ctx is not None and self.ctx.moves_done is not None:
            tl.addWidget(note(tr("{n} moved songs cannot be updated because moum deck already has a song at the new "
                                 "path. They are forgotten after the next update, or now:", n=len(p.forgettable))))
            fb = PillButton(tr("Forget"), 34, (14, 14), "RAISED", "INK", hover="WELL", size=13, weight=700)
            fb.clicked.connect(self._forget_skipped)
            self.forget_btn = fb
            tl.addWidget(fb, 0, Qt.AlignmentFlag.AlignLeft)
        tl.addStretch(1)
        grid.addWidget(tile)
        self.lay.addLayout(grid, 1)
        self._footer(tr("moum deck reads the new values the next time it starts."), tr("Update moum deck…"))

    def _forget_skipped(self) -> None:
        """Drop the player's `moves` records of relinks that can never apply (the new path already has a deck row)."""
        p = self.sync_plan()
        if p is None or self.ctx is None or self.ctx.moves_done is None:
            return
        done = p.forgettable
        if done:
            self.ctx.moves_done(done)
            gone = set(done)
            self.ctx.moves = [m for m in self.ctx.moves if m[0] not in gone]
            self._sync_cache = None
            self.rebuild()

    # rekordbox / Traktor --------------------------------------------------------------------------------------
    def _setup_file(self) -> None:
        s = self.state
        f = s["format"]
        grid = QHBoxLayout()
        grid.setSpacing(px(18))
        left = QVBoxLayout()
        left.setSpacing(px(18))
        left.addLayout(self._incl_grid(list(FILE_INCL)))
        g = QGridLayout()
        g.setHorizontalSpacing(px(14))
        g.setVerticalSpacing(px(10))
        g.setColumnMinimumWidth(0, px(110))
        r = self._songs_rows(g, 0)
        g.addWidget(label(tr("SAVE TO")), r, 0)
        row = QHBoxLayout()
        row.setSpacing(px(10))
        path = s[f"file_{f}"]
        row.addWidget(note(breakable(path) if path else tr("Not chosen yet."), 13, 600, "INK" if path else "MUTE"), 1)
        ch = PillButton(tr("Choose…"), 34, (14, 14), "RAISED", "INK", hover="WELL", size=13, weight=700)
        ch.clicked.connect(self._choose_file)
        row.addWidget(ch, 0, Qt.AlignmentFlag.AlignTop)
        g.addLayout(row, r, 1)
        g.setColumnStretch(1, 1)
        left.addLayout(g)
        how = (tr("In rekordbox: Preferences › Advanced › Database › rekordbox xml, choose this file, then find it "
                  "under rekordbox xml in the tree view and import the songs or playlists.")
               if f == "rekordbox" else
               tr("In Traktor: right-click Track Collection in the Browser Tree, choose Import Another Collection "
                  "and pick this file. Traktor's own collection is not replaced."))
        left.addWidget(note(how))
        left.addWidget(note(tr("The songs stay where they are; the file points to them. Cues and loops come from "
                               "moum deck's analysis.")))
        left.addStretch(1)
        grid.addLayout(left, 1)
        tile = Tile("TILE", 22)
        tile.setFixedWidth(px(340))
        tl = QVBoxLayout(tile)
        tl.setContentsMargins(px(20), px(20), px(20), px(20))
        tl.setSpacing(px(14))
        tl.addWidget(label(tr("SUMMARY")))
        n = self.song_count()
        npl = sum(1 for p in (self.ctx.playlists if self.ctx else [])) if s["incl"]["pls"] else 0
        tl.addWidget(Heading(trn("{n:,} song", "{n:,} songs", n), trn("{n:,} playlist", "{n:,} playlists", npl), 28, 1.02, -0.02))
        tl.addWidget(note(tr("Written to one file. Export again to replace it with the library as it is then.")))
        tl.addStretch(1)
        grid.addWidget(tile)
        self.lay.addLayout(grid, 1)
        self._footer(tr("Nothing is copied and no other program's data is changed."), tr("Export"))

    def _choose_file(self) -> None:
        f = self.state["format"]
        if self.ctx is None or self.ctx.choose_file is None:
            return
        cur = self.state[f"file_{f}"] or FILE_NAMES[f]
        path = self.ctx.choose_file(f, cur)
        if path:
            self.state[f"file_{f}"] = path
            if self.ctx.remember:
                self.ctx.remember(f"file_{f}", path)
            self.rebuild()

    def _footer(self, text: str, action: str) -> None:
        foot = QHBoxLayout()
        foot.setSpacing(px(10))
        ok, why = self.can_export()
        msg = note(why if (not ok and why) else text, 12, 600 if not ok else 500, "INK" if (not ok and why) else "MUTE")
        if not ok and self.plan_pending():
            self._check_lbls.append(msg)
        foot.addWidget(msg, 1)
        self.cancel_btn = PillButton(tr("Cancel"), 44, (20, 20), "TILE", "INK", hover="RAISED", size=14, weight=700)
        self.cancel_btn.clicked.connect(self.closed)
        foot.addWidget(self.cancel_btn)
        self.export_btn = PillButton(action, 44, (26, 26), "ACC" if ok else "WELL",
                                     "ACC_INK" if (ok or not theme.is_dark()) else "MUTE",
                                     hover="bright" if ok else None, size=14, weight=700)
        self.export_btn.fade_disabled = False
        self.export_btn.setEnabled(ok)
        if not ok:
            self.export_btn.setToolTip(why)
            self.export_btn.setAccessibleDescription(why)
        self.export_btn.clicked.connect(self.start)
        foot.addWidget(self.export_btn)
        self.foot_lay.addLayout(foot)

    # Export again (File menu): the last export's choices, shown once, then one button ---------------------------
    def describe_run(self) -> dict:
        """What this export was, as plain values for settings.json ("export_last_run")."""
        s = self.state
        d = self.drive()
        return {"format": s["format"], "dest": s["dest"], "dest_name": d["name"], "folder": s["folder"],
                "file": s.get(f"file_{s['format']}", "") if s["format"] in FILE_NAMES else "",
                "preset": s["preset"], "incl": dict(s["incl"]), "mode": s["mode"], "layout": s["layout"],
                "scope": s["scope"], "pls": [self.playlists[i][0] for i in sorted(s["pls"]) if i < len(self.playlists)],
                "srcs": sorted(s["srcs"]), "verify": bool(s["verify"]), "eject": bool(s["eject"]),
                "comment": bool(s["comment"])}

    def apply_run(self, run: dict) -> str:
        """Put the last export's choices in and show the summary ("again" step). "" = done, else why it cannot be."""
        why = again_problem(run, self.drives)
        if why:
            return why
        s = self.state
        incl = {k: bool(run.get("incl", {}).get(k, s["incl"][k])) for k in s["incl"]}
        names = [n for n, _c in self.playlists]
        pls = {names.index(n) for n in run.get("pls", []) if n in names}
        if run.get("scope") == "pls" and not pls:
            return tr("The playlists of the last export are not there any more. Use Export library… to choose again.")
        s.update(format=run["format"], dest=run.get("dest") or s["dest"], folder=run.get("folder") or "",
                 preset=run.get("preset") if run.get("preset") in PRESETS else s["preset"], incl=incl,
                 mode=run.get("mode") if run.get("mode") in ("add", "mirror") else s["mode"],
                 layout=run.get("layout") if run.get("layout") in ("deck", "keep", "aa") else s["layout"],
                 scope=run.get("scope") if run.get("scope") in ("all", "pls", "src") else "all", pls=pls,
                 srcs=set(run.get("srcs", [])), verify=bool(run.get("verify", True)), eject=bool(run.get("eject", True)),
                 comment=bool(run.get("comment", False)))
        if run["format"] in FILE_NAMES:
            s[f"file_{run['format']}"] = run.get("file", "")
        self._plan_cache = self._sync_cache = None
        self.show_step("again")
        return ""

    def _again_rows(self) -> list[tuple[str, str]]:
        s, f = self.state, self.state["format"]
        names = dict(FORMATS)
        rows = [(tr("FORMAT"), tr(names[f]))]
        if f == "deck":
            d = self.drive()
            rows.append((tr("DESTINATION"), s["folder"] if d["id"] == "folder" else d["name"]))
        elif f in FILE_NAMES:
            rows.append((tr("SAVE TO"), s[f"file_{f}"]))
        else:
            rows.append((tr("DESTINATION"), tr("moum deck on this PC")))
        n = self.song_count()
        scope = {"all": tr("Whole library"), "pls": tr("Playlists only"), "src": tr("Sources")}[s["scope"]]
        extra = ""
        if s["scope"] == "pls":
            extra = ": " + ", ".join(self.playlists[i][0] for i in sorted(s["pls"]) if i < len(self.playlists))
        elif s["scope"] == "src":
            from ..library.purchase_sources import source_label

            extra = ": " + ", ".join(source_label(k) for k in sorted(s["srcs"]))
        rows.append((tr("SONGS"), f"{scope}{extra} · {trn('{n:,} song', '{n:,} songs', n)}"))
        if f != "deck_pc":
            keys = [k for k, _l, _h in INCL if (k in FILE_INCL if f in FILE_NAMES else True) and s["incl"][k]]
            rows.append((tr("INCLUDE"), ", ".join(tr(lbl) for k, lbl, _h in INCL if k in keys) or "—"))
        if f == "deck":
            rows.append((tr("SYNC"), tr("Add and update") if s["mode"] == "add" else tr("Mirror")))
            rows.append((tr("FOLDERS"), {"deck": tr("moum deck layout"), "keep": tr("Same as library"),
                                         "aa": tr("Artist › Album")}[s["layout"]]))
            on, off = tr("on"), tr("off")
            tail = f"{tr('Verify files after copying')}: {on if s['verify'] else off}"
            if self.drive().get("eject"):
                tail += f" · {tr('Eject when finished')}: {on if s['eject'] else off}"
            rows.append((tr("OPTIONS"), tail))
        return rows

    def _again(self) -> None:
        s, f = self.state, self.state["format"]
        tile = Tile("TILE", 22)
        tl = QVBoxLayout(tile)
        tl.setContentsMargins(px(28), px(24), px(28), px(24))
        tl.setSpacing(px(12))
        tl.addWidget(label(tr("THE LAST EXPORT, AGAIN")))
        g = QGridLayout()
        g.setHorizontalSpacing(px(18))
        g.setVerticalSpacing(px(10))
        g.setColumnMinimumWidth(0, px(120))
        g.setColumnStretch(1, 1)
        for i, (k, v) in enumerate(self._again_rows()):
            g.addWidget(label(k), i, 0, Qt.AlignmentFlag.AlignTop)
            g.addWidget(note(breakable(v), 14, 600, "INK"), i, 1)
        tl.addLayout(g)
        if f == "deck":
            p = self.plan()
            gb = self.total_gb()
            if p is not None:
                files = sum(1 for i in p.items if i.copies)
                tl.addWidget(note(tr("To copy") + f": {trn('{n:,} file', '{n:,} files', files)} · {gb_text(gb)}", 13, 600))
            warn = self.dest_warning()
            if warn:
                tl.addWidget(note(warn, 12, 700, "INK"))
        elif f == "deck_pc":
            tl.addWidget(note(tr("moum deck's library on this PC is changed. A backup is saved next to it first "
                                 "(the newest {k} are kept), so it can be put back.", k=5), 13, 500))
            tl.addWidget(note(tr("Close moum deck before you continue. If it is open, nothing is written."), 13, 600, "INK"))
        self.lay.addWidget(tile)
        self.lay.addStretch(1)
        foot = QHBoxLayout()
        foot.setSpacing(px(10))
        ok, why = self.can_export()
        msg = note(why if not ok and why else tr("Nothing else is asked. Change… shows every choice."), 12,
                   600 if not ok else 500, "INK" if (not ok and why) else "MUTE")
        if not ok and self.plan_pending():
            self._check_lbls.append(msg)
        foot.addWidget(msg, 1)
        self.cancel_btn = PillButton(tr("Cancel"), 44, (20, 20), "TILE", "INK", hover="RAISED", size=14, weight=700)
        self.cancel_btn.clicked.connect(self.closed)
        foot.addWidget(self.cancel_btn)
        change = PillButton(tr("Change…"), 44, (20, 20), "TILE", "INK", hover="RAISED", size=14, weight=700)
        change.clicked.connect(lambda: self.show_step("setup"))
        foot.addWidget(change)
        self.change_btn = change
        self.export_btn = PillButton(tr("Start export"), 44, (26, 26), "ACC" if ok else "WELL",
                                     "ACC_INK" if (ok or not theme.is_dark()) else "MUTE",
                                     hover="bright" if ok else None, size=14, weight=700)
        self.export_btn.fade_disabled = False
        self.export_btn.setEnabled(ok)
        if not ok:
            self.export_btn.setToolTip(why)
        self.export_btn.clicked.connect(self._run_deck_pc if f == "deck_pc" else self.start)
        foot.addWidget(self.export_btn)
        self.foot_lay.addLayout(foot)

    # confirm (moum deck on this PC) ----------------------------------------------------------------------------
    def _confirm(self) -> None:
        p = self.sync_plan()
        tile = Tile("TILE", 22)
        tl = QHBoxLayout(tile)
        tl.setContentsMargins(px(28), px(28), px(28), px(28))
        tl.setSpacing(px(22))
        tl.addWidget(_Check("!", "WARN"), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(px(8))
        n = p.total if p is not None else 0
        col.addWidget(Text(trn("Write {n:,} song into moum deck?", "Write {n:,} songs into moum deck?", n), 24, 800, "INK", spacing_em=-0.02))
        col.addWidget(note(tr("moum deck's library on this PC is changed. A backup is saved next to it first "
                              "(the newest {k} are kept), so it can be put back.", k=5), 14, 500))
        col.addWidget(note(tr("Close moum deck before you continue. If it is open, nothing is written."), 14, 600, "INK"))
        tl.addLayout(col, 1)
        self.lay.addWidget(tile)
        foot = QHBoxLayout()
        foot.setSpacing(px(10))
        foot.addStretch(1)
        back = PillButton(tr("Back"), 44, (20, 20), "TILE", "INK", hover="RAISED", size=14, weight=700)
        back.clicked.connect(lambda: self.show_step("setup"))
        foot.addWidget(back)
        self.cancel_btn = back
        self.export_btn = PillButton(tr("Write to moum deck"), 44, (26, 26), "ACC", "ACC_INK", hover="bright", size=14,
                                     weight=700)
        self.export_btn.clicked.connect(self._run_deck_pc)
        foot.addWidget(self.export_btn)
        self.foot_lay.addLayout(foot)

    # running / done / error -------------------------------------------------------------------------------------
    def _running(self) -> None:
        s = self.state
        gb, n = self.total_gb(), self.song_count()
        prog = s["prog"]
        tile = Tile("TILE", 22)
        tl = QVBoxLayout(tile)
        tl.setContentsMargins(px(28), px(28), px(28), px(28))
        tl.setSpacing(px(14))
        phase = s.get("phase_text") or (tr("Copying music and artwork") if prog < 0.85 else (
            tr("Verifying copied files") if s["verify"] else tr("Writing playlists and analysis")))
        self.phase_lbl = label(phase.upper())
        tl.addWidget(self.phase_lbl)
        self.bar = ProgressBar(10, "ACC")
        self.bar.set_frac(prog)
        tl.addWidget(self.bar)
        rr = QHBoxLayout()
        self.count_lbl = Text(s.get("count_text") or tr("{a} of {b} files · {c} of {d}", a=f"{round(n * prog):,}", b=f"{n:,}",
                                                         c=gb_text(gb * prog), d=gb_text(gb)), 14, 700, "INK", tnum=True)
        rr.addWidget(self.count_lbl, 1)
        self.left_lbl = Text(s.get("left_text") or tr("— left"), 14, 700, "MUTE", Qt.AlignmentFlag.AlignRight, tnum=True)
        rr.addWidget(self.left_lbl)
        tl.addLayout(rr)
        self.file_lbl = Text(s.get("file", ""), 13, 500, "MUTE")
        tl.addWidget(self.file_lbl)
        self.lay.addWidget(tile)
        foot = QHBoxLayout()
        foot.addWidget(note(tr("You can keep listening while the export runs. Don't unplug the drive."), 12, 500), 1)
        self.cancel_btn = PillButton(tr("Cancel export"), 44, (20, 20), "TILE", "INK", hover="RAISED", size=14, weight=700)
        self.cancel_btn.clicked.connect(self._cancel_clicked)
        foot.addWidget(self.cancel_btn)
        self.foot_lay.addLayout(foot)

    def _done(self) -> None:
        s = self.state
        res = s.get("result")
        f = s["format"]
        tile = Tile("TILE", 22)
        tl = QHBoxLayout(tile)
        tl.setContentsMargins(px(28), px(28), px(28), px(28))
        tl.setSpacing(px(22))
        cancelled = bool(getattr(res, "cancelled", False))
        failed = len(getattr(res, "failed", []) or [])
        tl.addWidget(_Check("✓" if not cancelled else "–", "ACC" if not cancelled else "WARN"), 0,
                     Qt.AlignmentFlag.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(px(6))
        log_lines: list[str] = []
        if f == "deck" or res is None:
            d = self.drive()
            name = self.dest_name() if d["id"] == "folder" else d["name"]
            title = tr("Export cancelled") if cancelled else tr("{name} is up to date", name=name)
            col.addWidget(Text(title, 24, 800, "INK", spacing_em=-0.02))
            if res is None:
                n = self.song_count()
                col.addWidget(note(tr("{n} files copied.", n=f"{n:,}"), 14, 500))
                if s["verify"]:
                    col.addWidget(note(trn("{n:,} song verified.", "{n:,} songs verified.", n), 14, 600, "INK"))
            else:
                parts = [tr("{n} files copied", n=f"{res.copied:,}"), tr("{n} unchanged", n=f"{res.unchanged:,}")]
                if res.removed:
                    parts.append(tr("{n} removed", n=f"{res.removed:,}"))
                col.addWidget(note(tr(", ").join(parts) + tr("."), 14, 500))
                if s["verify"] and res.verified:
                    if res.verified_uncached == res.verified:      # every copy was read back from the drive itself
                        col.addWidget(note(trn("{n:,} song verified.", "{n:,} songs verified.", res.verified),
                                           14, 600, "INK"))
                    else:                                          # read through the file cache: do not claim more
                        col.addWidget(note(trn("{n:,} copy checked against the original.",
                                               "{n:,} copies checked against the originals.", res.verified),
                                           14, 600, "INK"))
                if res.mismatched:
                    names = ", ".join(Path(x).name for x in res.mismatched[:5]) + (" …" if len(res.mismatched) > 5 else "")
                    col.addWidget(note(tr("{n} files did not match their originals after copying, even after a second try, "
                                          "and were not kept: {names}", n=len(res.mismatched), names=names), 14, 600, "INK"))
                other = failed - len(res.mismatched)
                if other > 0:
                    col.addWidget(note(tr("{n} files could not be copied. See the log.", n=other), 14, 600, "INK"))
                log_lines = res.log
            if s.get("ejected"):
                col.addWidget(note(tr("{name} was ejected. You can unplug it.", name=d["name"]), 14, 600, "INK"))
            elif getattr(res, "eject_failed", False):
                col.addWidget(note(eject_message(res.eject_state or "failed", d["name"]), 14, 600, "INK"))
        elif f == "deck_pc":
            col.addWidget(Text(tr("moum deck is updated"), 24, 800, "INK", spacing_em=-0.02))
            col.addWidget(note(tr("{n} songs were updated. Backup: {path}", n=res.get("count", 0),
                                  path=breakable(res.get("backup", ""))), 14, 500))
            if res.get("stale"):
                col.addWidget(note(trn("{n:,} song was edited in moum deck after the preview, so moum deck's values "
                                       "were kept for it. See the log.",
                                       "{n:,} songs were edited in moum deck after the preview, so moum deck's values "
                                       "were kept for them. See the log.", res["stale"]), 14, 600, "INK"))
            log_lines = res.get("log", [])
        else:
            col.addWidget(Text(tr("{name} is ready", name=Path(res["path"]).name), 24, 800, "INK", spacing_em=-0.02))
            col.addWidget(note(f"{trn('{n:,} song', '{n:,} songs', res['songs'])} · {trn('{n:,} playlist', '{n:,} playlists', res['playlists'])} · "
                               + breakable(res["path"]),
                               14, 500))
            log_lines = [res["path"]]
        tl.addLayout(col, 1)
        self.lay.addWidget(tile)
        if s["show_log"] and log_lines:
            box = QPlainTextEdit("\n".join(log_lines))
            box.setReadOnly(True)
            box.setFont(theme.font(12, 500))
            box.setMinimumHeight(px(180))
            self.log_box = box
            self.lay.addWidget(box, 1)
        foot = QHBoxLayout()
        foot.setSpacing(px(10))
        foot.addStretch(1)
        log = PillButton(tr("Hide log") if s["show_log"] else tr("Show log"), 44, (20, 20), "TILE", "INK", hover="RAISED",
                         size=14, weight=700)
        log.setEnabled(bool(log_lines))
        log.clicked.connect(lambda: self.set_value("show_log", not s["show_log"]))
        foot.addWidget(log)
        self.log_btn = log
        if f in FILE_NAMES and res is not None and self.ctx is not None and self.ctx.reveal is not None:
            sh = PillButton(tr("Show in folder"), 44, (20, 20), "TILE", "INK", hover="RAISED", size=14, weight=700)
            sh.clicked.connect(lambda: self.ctx.reveal(res["path"]))
            foot.addWidget(sh)
        self.done_btn = PillButton(tr("Done"), 44, (26, 26), "INK", "PAPER", hover="bright", size=14, weight=700)
        self.done_btn.clicked.connect(self.closed)
        foot.addWidget(self.done_btn)
        self.foot_lay.addLayout(foot)

    def _error(self) -> None:
        s = self.state
        tile = Tile("TILE", 22)
        tl = QHBoxLayout(tile)
        tl.setContentsMargins(px(28), px(28), px(28), px(28))
        tl.setSpacing(px(22))
        tl.addWidget(_Check("!", "WARN"), 0, Qt.AlignmentFlag.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(px(6))
        col.addWidget(Text(s.get("error_title") or tr("Export failed"), 24, 800, "INK", spacing_em=-0.02))
        col.addWidget(note(s.get("error") or "", 14, 500))
        tl.addLayout(col, 1)
        self.lay.addWidget(tile)
        foot = QHBoxLayout()
        foot.setSpacing(px(10))
        foot.addStretch(1)
        back = PillButton(tr("Back"), 44, (20, 20), "TILE", "INK", hover="RAISED", size=14, weight=700)
        back.clicked.connect(lambda: self.show_step("setup"))
        foot.addWidget(back)
        self.done_btn = PillButton(tr("Close"), 44, (26, 26), "INK", "PAPER", hover="bright", size=14, weight=700)
        self.done_btn.clicked.connect(self.closed)
        foot.addWidget(self.done_btn)
        self.cancel_btn = back
        self.foot_lay.addLayout(foot)

    # ---- running the export -----------------------------------------------------------------------------------
    def busy(self) -> bool:
        """Running - and also when the worker has ended but its result has not reached _on_finished yet: closing
        then would skip deck's reload, forgetting the settled moves and remembering the run (review A19)."""
        return self._thread is not None

    def cancel(self) -> None:
        """Esc / clicking outside while running: stop (the drive's library is still written for what was
        copied); the panel closes when the worker has stopped."""
        self._cancel.set()
        self.state["close_after"] = True

    def _cancel_clicked(self) -> None:
        self._cancel.set()
        if self.cancel_btn is not None:
            self.cancel_btn.setEnabled(False)

    def wait(self, timeout: float = 30.0) -> bool:
        """Tests / shutdown: wait for the worker (the result is delivered by the queued signal)."""
        t = self._thread
        if t is not None:
            t.join(timeout)
        return t is None or not t.is_alive()

    def start(self) -> None:
        ok, _why = self.can_export()
        if not ok or self.busy():
            return
        f = self.state["format"]
        if f == "deck_pc":
            self.show_step("confirm")
            return
        if f in FILE_NAMES and not self.state[f"file_{f}"]:
            self._choose_file()
            if not self.state[f"file_{f}"]:
                return
        if f == "deck":
            self._run_deck_usb()
        else:
            self._run_file(f)

    def _go(self, work: Callable[[Callable[[dict], None]], object]) -> None:
        self._cancel.clear()
        self.state.update(result=None, error="", show_log=False, phase_text="", count_text="", left_text="",
                          file="", ejected=False)
        self.show_step("running", 0.0)
        bridge = self._bridge

        def report(d: dict) -> None:
            bridge.progress.emit(d)

        def body():
            try:
                out = work(report)
            except Exception as exc:  # noqa: BLE001 - shown on the error screen
                out = exc
            bridge.finished.emit(out)
        self._thread = threading.Thread(target=body, name="moum-export", daemon=True)
        self._thread.start()

    def _run_deck_usb(self) -> None:
        from ..library import export_deck_usb as usb
        from ..library.export_common import playlists_for, read_deck_extras

        s, c = self.state, self.ctx
        p = self.plan()
        if p is None:
            return
        opts = usb.Options(music=s["incl"]["music"], art=s["incl"]["art"], playlists=s["incl"]["pls"],
                           analysis=s["incl"]["ana"], player_db=s["incl"]["db"], verify=s["verify"],
                           player_files=list(c.player_files), artwork_dir=c.artwork_dir)
        pls = playlists_for(c.playlists, {i.track.uid for i in p.items}) if s["incl"]["pls"] else []
        deck_db = c.deck_db
        drive = self.drive()
        eject = s["eject"] and bool(drive.get("eject")) and c.eject is not None   # removable USB / external drives only
        root = p.root
        cancel = self._cancel.is_set
        t0 = time.monotonic()

        def work(report):
            from ..library import deck_sync

            report({"phase": "check", "frac": 0.0, "count": "", "left": "", "file": ""})
            if deck_sync.deck_running(deck_sync.deck_data_dir(deck_db) if deck_db is not None else None):   # same detection as "moum deck on this PC" (a slow look: not in the UI thread)
                raise deck_sync.DeckBusy("moum deck is running")
            ex = read_deck_extras(deck_db, [i.track.deck_id for i in p.items if i.track.deck_id is not None]) \
                if deck_db is not None else usb.DeckExtras()

            def prog(phase, done, total, bdone, btotal, name):
                el = time.monotonic() - t0
                left = (el / bdone * (btotal - bdone)) if bdone and btotal else None
                report({"phase": phase, "frac": (bdone / btotal) if btotal else (done / total if total else 1.0),
                        "count": tr("{a} of {b} files · {c} of {d}", a=f"{done:,}", b=f"{total:,}",
                                    c=gb_text(bdone / 1024 ** 3), d=gb_text(btotal / 1024 ** 3)),
                        "left": tr("{t} left", t=time_text(left).replace("about ", "").replace("約", "")) if left is not None else tr("— left"),
                        "file": name})
            res = usb.run(p, pls, ex, opts, prog, cancel)
            bad = [f for f in res.failed if f[1] != "file not found"]
            if eject and not res.cancelled and not bad:      # a drive with a failed copy stays mounted for a look
                report({"phase": "eject", "frac": 1.0, "count": "", "left": "", "file": ""})
                try:
                    r = c.eject(str(root))
                    state = r if isinstance(r, str) else ("ejected" if r else "failed")   # a bool from an older hook
                except Exception:  # noqa: BLE001 - an eject that fails never costs the export result
                    state = "failed"
                res.eject_state = state
                res.ejected = state == "ejected"
                res.eject_failed = not res.ejected
            return res
        self._go(work)

    def _run_deck_pc(self) -> None:
        from ..library import deck_sync

        c = self.ctx
        p = self.sync_plan()
        if p is None or not (p.changes or p.relinks):
            return
        if c.before_deck_write is not None:
            c.before_deck_write()                # in the UI thread: the player lets go of deck's database
        deck_db = c.deck_db

        def work(report):
            from ..library import deck_link

            report({"phase": "deck", "frac": 0.3, "count": trn("{n:,} song", "{n:,} songs", p.total), "left": "", "file": ""})
            backup = deck_sync.apply(p)
            # moved songs now outside every folder moum deck scans: register their folder (deck scans it; no new songs)
            if p.relinked and deck_db is not None:
                try:      # only folders the user already keeps the library in (never e.g. a Downloads folder)
                    dirs = [os.path.dirname(r.new) for r in p.relinked
                            if any(deck_link.is_under(r.new, root) for root in c.roots if root)]
                    deck_link.register_folders(deck_db, dirs)
                except Exception:  # noqa: BLE001 - the re-pointing is done; the folder can be added in moum deck
                    pass
            report({"phase": "deck", "frac": 1.0, "count": trn("{n:,} song", "{n:,} songs", p.total), "left": "", "file": ""})
            stale = {c.deck_id for c in p.stale}
            return {"count": p.total - len(stale), "backup": str(backup), "plan": p, "stale": len(stale),
                    "log": [f"backup: {backup}"]
                           + [f"{c.title}: changed in moum deck after the preview, deck's value kept" for c in p.stale]
                           + [f"{r.title}: file path {r.old} -> {r.new}" for r in p.relinked]
                           + [f"{r.title}: not moved, {r.reason} (forgotten)" for r in p.relink_skipped
                              if r.reason == deck_sync.DUP_REASON]
                           + [f"{ch.title}: " + ", ".join(ch.fields) for ch in p.changes if ch.deck_id not in stale]}
        self._go(work)

    def _run_file(self, f: str) -> None:
        from ..library import export_rekordbox, export_traktor
        from ..library.export_common import playlists_for, read_deck_extras

        s, c = self.state, self.ctx
        path = s[f"file_{f}"]
        tracks = self._export_tracks()
        pls = playlists_for(c.playlists, {t.uid for t in tracks}) if s["incl"]["pls"] else []
        analysis = s["incl"]["ana"]
        deck_db = c.deck_db
        writer = export_rekordbox if f == "rekordbox" else export_traktor

        def work(report):
            report({"phase": "file", "frac": 0.2, "count": trn("{n:,} song", "{n:,} songs", len(tracks)), "left": "", "file": Path(path).name})
            ex = read_deck_extras(deck_db, [t.deck_id for t in tracks if t.deck_id is not None], waveforms=False) \
                if (deck_db is not None and analysis) else None
            out = writer.write(path, tracks, pls, ex, analysis=analysis)
            return {"path": str(out), "songs": len(tracks), "playlists": len(pls)}
        self._go(work)

    _PHASES = {"copy": "Copying music and artwork", "remove": "Removing songs no longer chosen",
               "library": "Writing playlists and analysis", "done": "Finishing", "deck": "Writing to moum deck",
               "file": "Writing the file", "check": "Checking that moum deck is closed",
               "verify": "Verifying copied files", "eject": "Ejecting the drive"}   # shown through tr()

    def _on_progress(self, d: dict) -> None:
        s = self.state
        s["prog"] = float(d.get("frac") or 0.0)
        s["phase_text"] = tr(self._PHASES.get(d.get("phase"), "")) if d.get("phase") in self._PHASES else ""
        s["count_text"], s["left_text"], s["file"] = d.get("count", ""), d.get("left", ""), d.get("file", "")
        if s["step"] != "running" or self.bar is None:
            return
        now = time.monotonic()
        if now - self._last_paint < 0.08 and s["prog"] < 1.0:
            return
        self._last_paint = now
        try:
            self.bar.set_frac(s["prog"])
            self.phase_lbl.setText(s["phase_text"].upper())
            self.count_lbl.setText(s["count_text"])
            self.left_lbl.setText(s["left_text"])
            self.file_lbl.setText(s["file"])
        except RuntimeError:                       # widgets already gone
            pass

    def _on_finished(self, out) -> None:
        from ..library.deck_sync import DeckBusy
        from ..library.export_deck_usb import UnknownTrigger

        s = self.state
        f = s["format"]
        self._thread = None
        if f == "deck_pc" and self.ctx is not None and self.ctx.after_deck_write is not None:
            self.ctx.after_deck_write()            # read deck's library again (also after a refusal)
        if isinstance(out, DeckBusy):
            s["error_title"] = tr("moum deck is open")
            s["error"] = (tr("Close moum deck and try again. Nothing was written and no backup was needed.")
                          if f == "deck_pc" else
                          tr("Close moum deck and try again. Nothing was copied or written to the drive."))
            self._sync_cache = None
            self.show_step("error")
        elif isinstance(out, UnknownTrigger):      # the drive's library was made somewhere else: left alone
            s["error_title"] = tr("The drive's library was not changed")
            if getattr(out, "no_schema", False):     # review R3: say the real cause
                s["error"] = tr("moum player could not read moum deck's library on this PC, so it could not check the "
                                "moum deck library on this drive and did not touch the drive. Open moum deck once, "
                                "close it, and try again.")
            else:
                s["error"] = tr("The moum deck library on this drive contains database rules (triggers) that moum deck "
                                "on this PC does not create, so moum player did not touch the drive. Open moum deck "
                                "and export to this drive once from there, or use another drive. Deleting the "
                                ".moum_deck folder on the drive also works, but the playlists and cues on the drive "
                                "are then lost.")
            self.show_step("error")
        elif isinstance(out, Exception):
            s["error_title"] = tr("Export failed")
            s["error"] = f"{type(out).__name__}: {out}"
            self.show_step("error")
        else:
            s["result"] = out
            s["ejected"] = bool(getattr(out, "ejected", False))
            if getattr(out, "eject_failed", False) and self.ctx is not None and self.ctx.toast is not None:
                self.ctx.toast(eject_message(getattr(out, "eject_state", "") or "failed", self.drive()["name"]))
            sp = out.get("plan") if isinstance(out, dict) else None
            if f == "deck_pc" and sp is not None and self.ctx is not None and self.ctx.moves_done is not None:
                done = [r.player_old for r in sp.relinked] + list(sp.relink_settled) + list(sp.forgettable)
                if done:
                    self.ctx.moves_done(done)         # here (the UI thread): player.db's connection is this thread's
                    self.ctx.moves = [m for m in self.ctx.moves if m[0] not in set(done)]
            self._plan_cache = self._sync_cache = None
            if (self.ctx is not None and self.ctx.remember_run is not None and not getattr(out, "cancelled", False)
                    and not s.get("close_after")):
                self.ctx.remember_run(self.describe_run())          # File > Export again repeats exactly this
            self.show_step("done")
            self.exported.emit(f)
        if s.pop("close_after", False):
            self.closed.emit()

    def hideEvent(self, e):
        if e.spontaneous():                        # the window was minimised: the panel is still there
            super().hideEvent(e)
            return
        if self.busy():
            self._cancel.set()
        if self._plan_run is not None:
            self._plan_run[1].set()
            self._plan_run = None
        super().hideEvent(e)


def mounted_drives() -> list[dict]:
    """The computer's volumes for the DESTINATION cards (read only): removable / other drives first,
    at most two, then "Choose folder…"."""
    import os

    from PySide6.QtCore import QStorageInfo

    sysdrive = (os.environ.get("SystemDrive", "C:") + "\\").lower()
    from ..platform.eject import drive_kind

    vols = []
    for v in QStorageInfo.mountedVolumes():
        if not v.isValid() or not v.isReady() or v.bytesTotal() <= 0:
            continue
        root = v.rootPath().replace("/", "\\").lower()
        bus = drive_kind(v.rootPath())
        vols.append((root == sysdrive, bus not in ("removable", "usb"), v, bus))
    vols.sort(key=lambda x: x[:2])                  # USB sticks and external drives first, the system drive last
    out = []
    for is_sys, _other, v, bus in vols[:2]:
        name = v.displayName() or v.rootPath()
        out.append({"id": v.rootPath(), "name": name, "kind": "System drive" if is_sys else "Drive",
                    "bus": bus, "eject": bus in ("removable", "usb") and not is_sys,
                    "fs": bytes(v.fileSystemType()).decode(errors="ignore") or "—",
                    "cap": v.bytesTotal() / 1024 ** 3, "free": v.bytesAvailable() / 1024 ** 3,
                    "last": "Not exported yet"})     # kind / last are shown through tr()
    out.append({"id": "folder", "name": tr("Choose folder…"), "kind": "Folder", "fs": "", "cap": 0, "free": 0,
                "last": "Any folder"})
    return out


def eject_drive(root: str) -> str:
    """Flush and safely eject the drive (platform/eject.py): ejected / written / in_use / denied / failed."""
    from ..platform.eject import eject_volume

    return eject_volume(root)
