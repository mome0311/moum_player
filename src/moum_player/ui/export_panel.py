"""Export library - the SHELL of the mock-up's three screens (request §3: screens only; the Export button
is disabled with "Coming soon"; nothing is copied, no drive is written, no export setting is saved).

1080 wide (max 820 high), --ground, radius 28, padding 26/28/24, gap 18:
  setup    DESTINATION cards, PURPOSE presets, INCLUDE, SONGS / SYNC / FOLDERS, the --tile SUMMARY,
           Verify / Eject, footer note + Cancel / Export (disabled: Coming soon)
  running  phase, 10 px --acc bar, "N of M files · x of y", time left, current file, Cancel export
  done     64 px --acc check, "<drive> is up to date", counts, "You can unplug it.", Show log / Done
The running / done screens can only be shown for a preview (`show_step`), never by a real export.

Destinations are the computer's real volumes (QStorageInfo: name, file system, size, free - read only)
plus "Choose folder…". Song counts and sizes come from the library (size = an estimate from the
durations, like the mock-up's own arithmetic); New / Changed / Unchanged are "—" since nothing is
compared yet."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPen
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import theme
from .i18n import tr
from .settings_panel import EXPORT_SOON
from .theme import px, pxf, qc
from .widgets import CheckBox, Heading, PillButton, ProgressBar, Segmented, Text, Tile, _Button, elide, painter

PRESETS = {
    "dj": ("DJ USB", "Music, artwork, playlists and analysis, laid out the way moum deck reads a USB.",
           {"music": True, "art": True, "pls": True, "ana": True, "edits": True, "db": False}, "add", "deck"),
    "backup": ("Backup", "Everything, including the library database and settings, as an exact copy.",
               {"music": True, "art": True, "pls": True, "ana": True, "edits": True, "db": True}, "mirror", "keep"),
    "pc": ("Another PC", "The library with relative paths, so moum player on another PC opens it as-is.",
           {"music": True, "art": True, "pls": True, "ana": True, "edits": True, "db": True}, "mirror", "keep"),
}
INCL = (("music", "Music files", "FLAC, MP3, M4A, WAV"), ("art", "Artwork", "Album covers"),
        ("pls", "Playlists", "From moum deck"), ("ana", "moum deck analysis", "BPM, key, cues, beat grid"),
        ("edits", "Library edits", "Properties and sources changed here"),
        ("db", "Library database & settings", "Needed to open the library on another PC"))
MB_PER_SEC = 0.11            # the mock-up's estimate (about 900 kbit/s, FLAC-like)


def gb_text(v: float) -> str:
    if v >= 100:
        return f"{round(v):,} GB"
    if v >= 1:
        return f"{v:.1f} GB"
    return f"{max(1, round(v * 1024))} MB"


def label(text: str) -> Text:
    return Text(text, 11, 700, "MUTE", spacing_em=0.06)


def note(text: str, size: float = 12, weight: int = 500, color: str = "MUTE", wrap: bool = True) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {theme.PALETTES[theme.current_name()][color]}; background: transparent;")
    return lab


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
    """64 px --acc disc with a ✓ (done screen)."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(px(64), px(64))

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("ACC"))
        p.drawEllipse(QRectF(self.rect()))
        p.setFont(theme.font(28, 800))
        p.setPen(qc("ACC_INK"))
        p.drawText(QRectF(self.rect()), int(Qt.AlignmentFlag.AlignCenter), "✓")


def _clear(lay) -> None:
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif it.layout() is not None:
            _clear(it.layout())


class ExportPanel(QWidget):
    """drives: [{"id", "name", "kind", "fs", "cap" (GB), "free" (GB), "last"}] - the last one may be the
    "Choose folder…" card (cap 0). songs: number of songs; seconds: their total duration;
    playlists: [(name, n)]."""

    closed = Signal()

    def __init__(self, drives: list[dict], songs: int, seconds: float, playlists: list[tuple[str, int]], parent=None):
        super().__init__(parent)
        self.drives, self.n, self.secs, self.playlists = drives, songs, seconds, playlists
        p = PRESETS["dj"]
        self.state = {"step": "setup", "dest": drives[0]["id"] if drives else "folder", "preset": "dj",
                      "incl": dict(p[2]), "mode": p[3], "layout": p[4], "scope": "all", "pls": {0, 1},
                      "verify": True, "eject": True, "prog": 0.0}
        self.setAccessibleName("Export library")
        self.setMinimumSize(px(760), px(400))
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(px(28), px(26), px(28), px(24))
        self.lay.setSpacing(px(18))
        self.export_btn: PillButton | None = None
        self.cancel_btn: PillButton | None = None
        self.done_btn: PillButton | None = None
        self.rebuild()

    def sizeHint(self):
        lay = self.layout()
        h = lay.heightForWidth(px(1080)) if lay.hasHeightForWidth() else lay.sizeHint().height()
        return QSize(px(1080), min(px(820), max(h, lay.sizeHint().height())))

    # ---- values ------------------------------------------------------------------------------------------
    def drive(self) -> dict:
        return next((d for d in self.drives if d["id"] == self.state["dest"]), self.drives[0] if self.drives else
                    {"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0,
                     "last": ""})

    def total_gb(self) -> float:
        s = self.state
        secs = self.secs if s["scope"] == "all" else 0.0
        n = self.n if s["scope"] == "all" else sum(self.playlists[i][1] for i in s["pls"] if i < len(self.playlists))
        if s["scope"] != "all" and self.n:
            secs = self.secs * n / self.n
        gb = (secs * MB_PER_SEC / 1024) if s["incl"]["music"] else 0.0
        return gb + (0.05 if s["incl"]["db"] else 0.0) + (0.02 if s["incl"]["art"] else 0.0)

    def song_count(self) -> int:
        s = self.state
        if s["scope"] == "all":
            return self.n
        return sum(self.playlists[i][1] for i in s["pls"] if i < len(self.playlists))

    def dest_name(self) -> str:
        d = self.drive()
        return "a folder" if d["id"] == "folder" else d["name"]

    # ---- building -------------------------------------------------------------------------------------------
    def show_step(self, step: str, prog: float = 0.0) -> None:
        """setup / running / done (running and done: preview only)."""
        self.state["step"] = step if step in ("setup", "running", "done") else "setup"
        self.state["prog"] = prog
        self.rebuild()

    def set_value(self, key: str, value) -> None:
        if key == "preset":
            p = PRESETS[value]
            self.state.update(preset=value, incl=dict(p[2]), mode=p[3], layout=p[4])
        else:
            self.state[key] = value
        self.rebuild()

    def rebuild(self) -> None:
        _clear(self.lay)
        s = self.state
        head = QHBoxLayout()
        head.setSpacing(px(16))
        self.heading = Heading("Export library", f"to {self.dest_name()}", 30, 1.02, -0.025)
        head.addWidget(self.heading, 1, Qt.AlignmentFlag.AlignTop)
        sub = note(tr("USB, HDD or folder · for DJ use, backup or another PC"), 13, 600, wrap=False)
        sub.setContentsMargins(0, px(6), 0, 0)
        head.addWidget(sub, 0, Qt.AlignmentFlag.AlignTop)
        self.lay.addLayout(head)
        getattr(self, "_" + s["step"])()
        # widgets added to a visible panel are shown by a queued call: run it now, so the size is right
        from PySide6.QtCore import QCoreApplication, QEvent

        QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall)
        self.layout().activate()
        self.updateGeometry()
        par = self.parentWidget()
        if par is not None and hasattr(par, "_place"):
            par._place()

    def _seg(self, key: str, opts) -> Segmented:
        sg = Segmented(list(opts), self.state[key], track="WELL", vpad=6)
        sg.setAccessibleName(key.title())
        sg.changed.connect(lambda v, k=key: self.set_value(k, v))
        return sg

    def _setup(self) -> None:
        s, d = self.state, self.drive()
        grid = QHBoxLayout()
        grid.setSpacing(px(18))
        left = QVBoxLayout()
        left.setSpacing(px(18))

        box = QVBoxLayout()
        box.setSpacing(px(8))
        box.addWidget(label("DESTINATION"))
        row = QHBoxLayout()
        row.setSpacing(px(10))
        self.dest_cards = {}
        for dv in self.drives:
            cap = dv["cap"]
            c = Card(dv["name"], f"{dv['kind']} · {dv['fs']} · {gb_text(cap)}" if cap else tr("Any folder or network drive"),
                     bar=(1 - dv["free"] / cap) if cap else None,
                     foot=(dv.get("last") or "", f"{gb_text(dv['free'])} free" if cap else ""))
            c.setChecked(dv["id"] == s["dest"])
            c.clicked.connect(lambda _c=False, i=dv["id"]: self.set_value("dest", i))
            row.addWidget(c, 1, Qt.AlignmentFlag.AlignTop)
            self.dest_cards[dv["id"]] = c
        box.addLayout(row)
        left.addLayout(box)

        box = QVBoxLayout()
        box.setSpacing(px(8))
        box.addWidget(label("PURPOSE"))
        row = QHBoxLayout()
        row.setSpacing(px(10))
        for k, (lbl, desc, *_r) in PRESETS.items():
            c = Card(lbl, desc=tr(desc))
            c.setChecked(k == s["preset"])
            c.clicked.connect(lambda _c=False, k=k: self.set_value("preset", k))
            row.addWidget(c, 1)
        box.addLayout(row)
        left.addLayout(box)

        g = QGridLayout()
        g.setHorizontalSpacing(px(18))
        g.setVerticalSpacing(px(8))
        g.addWidget(label("INCLUDE"), 0, 0, 1, 2)
        for i, (k, lbl, hint) in enumerate(INCL):
            cb = InclBox(lbl, hint)
            cb.setChecked(s["incl"][k])
            cb.toggled.connect(lambda on, k=k: (s["incl"].__setitem__(k, on), self.rebuild()))
            g.addWidget(cb, 1 + i // 2, i % 2)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 1)
        left.addLayout(g)

        g = QGridLayout()
        g.setHorizontalSpacing(px(14))
        g.setVerticalSpacing(px(10))
        g.setColumnMinimumWidth(0, px(110))
        r = 0
        g.addWidget(label("SONGS"), r, 0)
        g.addWidget(self._seg("scope", [("all", "Whole library"), ("pls", "Playlists only")]), r, 1,
                    Qt.AlignmentFlag.AlignLeft)
        r += 1
        if s["scope"] == "pls":
            chips = QHBoxLayout()
            chips.setSpacing(px(6))
            for i, (name, n) in enumerate(self.playlists[:8]):
                on = i in s["pls"]
                b = PillButton(f"{name} · {n}", 30, (12, 12), "INK" if on else "RAISED", "PAPER" if on else "INK",
                               hover=None, size=12, weight=700)
                b.clicked.connect(lambda _c=False, i=i: (s["pls"].symmetric_difference_update({i}), self.rebuild()))
                chips.addWidget(b)
            chips.addStretch(1)
            g.addLayout(chips, r, 1)
            r += 1
        g.addWidget(label("SYNC"), r, 0)
        g.addWidget(self._seg("mode", [("add", "Add and update"), ("mirror", "Mirror")]), r, 1, Qt.AlignmentFlag.AlignLeft)
        r += 1
        where = "the folder" if d["id"] == "folder" else d["name"]
        g.addWidget(note(tr("Songs removed from the library are also removed from {where}.", where=where)
                         if s["mode"] == "mirror" else
                         tr("Nothing is deleted. Files already on the drive that are not in the library are left alone.")),
                    r, 1)
        r += 1
        g.addWidget(label("FOLDERS"), r, 0)
        g.addWidget(self._seg("layout", [("deck", "moum deck layout"), ("keep", "Same as library"),
                                         ("aa", "Artist › Album")]), r, 1, Qt.AlignmentFlag.AlignLeft)
        g.setColumnStretch(1, 1)
        left.addLayout(g)
        left.addStretch(1)
        grid.addLayout(left, 1)

        tile = Tile("TILE", 22)
        tile.setFixedWidth(px(340))
        tl = QVBoxLayout(tile)
        tl.setContentsMargins(px(20), px(20), px(20), px(20))
        tl.setSpacing(px(14))
        tl.addWidget(label("SUMMARY"))
        gb, n = self.total_gb(), self.song_count()
        tl.addWidget(Heading(f"{n:,} songs", gb_text(gb), 28, 1.02, -0.02))
        sg = QGridLayout()
        sg.setSpacing(px(8))
        stats = [("New", "—"), ("Changed", "—")] + ([("Removed", "—")] if s["mode"] == "mirror" else []) + \
                [("Unchanged", "—")]
        for i, (k, v) in enumerate(stats):
            sg.addWidget(_Stat(k, v), i // 2, i % 2)
        tl.addLayout(sg)
        for k, v in (("To copy", f"{n:,} files · {gb_text(gb)}"), ("Time", "—")):
            rr = QHBoxLayout()
            rr.addWidget(Text(k, 13, 600, "MUTE"))
            rr.addStretch(1)
            rr.addWidget(Text(v, 13, 600, "INK", Qt.AlignmentFlag.AlignRight, tnum=True))
            tl.addLayout(rr)
        cap = d["cap"]
        if cap:
            tl.addWidget(_CapBar(1 - d["free"] / cap, min(1.0, gb / cap)))
            tl.addWidget(note(f"{gb_text(max(0.0, d['free'] - gb))} free after export", 12, 600))
            if gb > d["free"]:
                tl.addWidget(note(tr("Not enough space on {name}. Free {need} or choose fewer songs.", name=d["name"],
                                     need=gb_text(gb - d["free"])), 12, 600, "INK"))
        if s["preset"] == "dj" and d.get("fs") == "exFAT":
            tl.addWidget(note(tr("exFAT works with moum deck on Windows and Mac.")))
        tl.addStretch(1)
        v = CheckBox("Verify files after copying")
        v.setChecked(s["verify"])
        v.toggled.connect(lambda on: s.__setitem__("verify", on))
        tl.addWidget(v)
        if cap:
            ej = CheckBox("Eject when finished")
            ej.setChecked(s["eject"])
            ej.toggled.connect(lambda on: s.__setitem__("eject", on))
            tl.addWidget(ej)
        grid.addWidget(tile)
        self.lay.addLayout(grid, 1)

        foot = QHBoxLayout()
        foot.setSpacing(px(10))
        foot.addWidget(note(tr("Only new and changed files are copied. Export again any time to bring the drive up to "
                               "date."), 12, 500), 1)
        soon = PillButton("Coming soon", 30, (12, 12), "RAISED", "MUTE", hover=None, size=12, weight=700)
        soon.setToolTip(tr(EXPORT_SOON))
        soon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        soon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        foot.addWidget(soon)
        self.cancel_btn = PillButton("Cancel", 44, (20, 20), "TILE", "INK", hover="RAISED", size=14, weight=700)
        self.cancel_btn.clicked.connect(self.closed)
        foot.addWidget(self.cancel_btn)
        # disabled = --well (README), drawn at full strength: it is the dialog's main button
        self.export_btn = PillButton("Export", 44, (26, 26), "WELL", "ACC_INK" if not theme.is_dark() else "MUTE",
                                     hover=None, size=14, weight=700)
        self.export_btn.fade_disabled = False
        self.export_btn.setEnabled(False)
        self.export_btn.setToolTip(tr(EXPORT_SOON))
        self.export_btn.setAccessibleDescription(tr(EXPORT_SOON))
        foot.addWidget(self.export_btn)
        self.lay.addLayout(foot)

    def _running(self) -> None:
        s, d = self.state, self.drive()
        gb, n = self.total_gb(), self.song_count()
        prog = s["prog"]
        tile = Tile("TILE", 22)
        tl = QVBoxLayout(tile)
        tl.setContentsMargins(px(28), px(28), px(28), px(28))
        tl.setSpacing(px(14))
        phase = "Copying music and artwork" if prog < 0.85 else (
            "Verifying copied files" if s["verify"] else "Writing playlists and analysis")
        tl.addWidget(label(phase.upper()))
        bar = ProgressBar(10, "ACC")
        bar.set_frac(prog)
        tl.addWidget(bar)
        rr = QHBoxLayout()
        rr.addWidget(Text(f"{round(n * prog):,} of {n:,} files · {gb_text(gb * prog)} of {gb_text(gb)}", 14, 700, "INK",
                          tnum=True), 1)
        rr.addWidget(Text("— left", 14, 700, "MUTE", Qt.AlignmentFlag.AlignRight, tnum=True))
        tl.addLayout(rr)
        tl.addWidget(Text(s.get("file", ""), 13, 500, "MUTE"))
        self.lay.addWidget(tile)
        foot = QHBoxLayout()
        foot.addWidget(note(tr("You can keep listening while the export runs. Don't unplug the drive."), 12, 500), 1)
        self.cancel_btn = PillButton("Cancel export", 44, (20, 20), "TILE", "INK", hover="RAISED", size=14, weight=700)
        self.cancel_btn.clicked.connect(self.closed)
        foot.addWidget(self.cancel_btn)
        self.lay.addLayout(foot)

    def _done(self) -> None:
        s, d = self.state, self.drive()
        n = self.song_count()
        tile = Tile("TILE", 22)
        tl = QHBoxLayout(tile)
        tl.setContentsMargins(px(28), px(28), px(28), px(28))
        tl.setSpacing(px(22))
        tl.addWidget(_Check(), 0, Qt.AlignmentFlag.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(px(6))
        name = "Folder" if d["id"] == "folder" else d["name"]
        col.addWidget(Text(f"{name} is up to date", 24, 800, "INK", spacing_em=-0.02))
        col.addWidget(note(f"{n:,} files copied" + (", all verified." if s["verify"] else "."), 14, 500))
        if s["eject"] and d["cap"]:
            col.addWidget(note(tr("{name} was ejected. You can unplug it.", name=d["name"]), 14, 600, "INK"))
        tl.addLayout(col, 1)
        self.lay.addWidget(tile)
        foot = QHBoxLayout()
        foot.setSpacing(px(10))
        foot.addStretch(1)
        log = PillButton("Show log", 44, (20, 20), "TILE", "INK", hover="RAISED", size=14, weight=700)
        log.setEnabled(False)
        log.setToolTip(tr(EXPORT_SOON))
        foot.addWidget(log)
        self.done_btn = PillButton("Done", 44, (26, 26), "INK", "PAPER", hover="bright", size=14, weight=700)
        self.done_btn.clicked.connect(self.closed)
        foot.addWidget(self.done_btn)
        self.lay.addLayout(foot)


def mounted_drives() -> list[dict]:
    """The computer's volumes for the DESTINATION cards (read only): removable / other drives first,
    at most two, then "Choose folder…"."""
    import os

    from PySide6.QtCore import QStorageInfo

    sysdrive = (os.environ.get("SystemDrive", "C:") + "\\").lower()
    vols = []
    for v in QStorageInfo.mountedVolumes():
        if not v.isValid() or not v.isReady() or v.bytesTotal() <= 0:
            continue
        root = v.rootPath().replace("/", "\\").lower()
        vols.append((root == sysdrive, v))
    vols.sort(key=lambda x: x[0])
    out = []
    for is_sys, v in vols[:2]:
        name = v.displayName() or v.rootPath()
        out.append({"id": v.rootPath(), "name": name, "kind": "System drive" if is_sys else "Drive",
                    "fs": bytes(v.fileSystemType()).decode(errors="ignore") or "—",
                    "cap": v.bytesTotal() / 1024 ** 3, "free": v.bytesAvailable() / 1024 ** 3,
                    "last": "Not exported yet"})
    out.append({"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0,
                "last": "Any folder"})
    return out
