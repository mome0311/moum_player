"""Settings > Library > Purchase sources: the list of sources with Add / Rename / Move up-down / Hide / Delete.

Built-in sources (Bandcamp, Beatport, iTunes Store, CD, Other) can be hidden but not renamed or deleted; the
ones the user added can be renamed, hidden, reordered and deleted. Deleting a source that songs use asks where
those songs go (another source, or no source) and does it in one step. Names the user typed are shown as typed
(never translated). Every source has an icon (a small built-in one by default, or one of the built-in set, or an
image of the user's own: the button at the left of the row opens the icon picker under it). All changes go
through MainWindow (player.db) - this widget only draws the list."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QPainterPath, QPen
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QVBoxLayout, QWidget

from ..library import purchase_sources as psrc
from ..library import source_icons
from . import icons, theme
from .i18n import tr, trn
from .theme import px, pxf, qc
from .widgets import PillButton, PopupMenu, Text, _Button, add_action, field, painter, plain_tip

ICON_NAMES = {"store": "Store", "download": "Download", "disc": "Disc", "vinyl": "Vinyl record",
              "cassette": "Cassette", "gift": "Gift", "cloud": "Cloud", "other": "Other"}


def _small(text: str, tip: str = "", w_pad: int = 12, primary: bool = False) -> PillButton:
    b = PillButton(text, 30, (w_pad, w_pad), "INK" if primary else "", "PAPER" if primary else "INK",
                   hover=None if primary else "WELL", size=12, weight=700)
    if tip:
        b.setToolTip(tip)
        b.setAccessibleName(tip)
    return b


class _IconChoice(_Button):
    """One square of the picker: a built-in icon (the ring marks the one in use) or, with `key`, the source's
    current icon as a big preview."""

    def __init__(self, icon: str | None = None, size: float = 36, key: str | None = None, selected: bool = False,
                 tip: str = ""):
        super().__init__()
        self.icon, self.size_, self.key, self.selected = icon, size, key, selected
        self.setFixedSize(px(size), px(size))
        if tip:
            self.setToolTip(tip)
            self.setAccessibleName(tip)

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        rad = pxf(10)
        if self.icon is not None and (self.selected or self.hovered()):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("PAPER" if self.selected else "WELL"))
            p.drawRoundedRect(r, rad, rad)
        isz = px(self.size_ * (0.56 if self.icon is not None else 0.78))
        dpr = self.devicePixelRatioF()
        if self.icon is not None:
            pm = icons.pixmap("src_" + self.icon, theme.INK, isz, dpr)
        else:
            pm = icons.source_pixmap(self.key, theme.INK, isz, dpr)
        icons.draw_pixmap_centered(p, pm, r)
        if self.selected:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qc("ACC"), pxf(2)))
            p.drawRoundedRect(r.adjusted(pxf(1), pxf(1), -pxf(1), -pxf(1)), rad, rad)
        path = QPainterPath()
        path.addRoundedRect(r.adjusted(pxf(1), pxf(1), -pxf(1), -pxf(1)), rad, rad)
        self._focus_ring(p, path)


class _IconPicker(QWidget):
    """Under a source's row: its icon big, the built-in icons to pick from, "Choose image…" for the user's own
    PNG / JPEG / SVG / ICO, and "Remove icon" (back to the default)."""

    def __init__(self, mgr: "SourcesManager", s: psrc.Source, writable: bool):
        super().__init__()
        self.mgr, self.src = mgr, s
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(14), px(10), px(14), px(12))
        lay.setSpacing(px(10))
        top = QHBoxLayout()
        top.setSpacing(px(10))
        self.preview = _IconChoice(None, 48, s.key, tip=tr("The icon now in use"))
        self.preview.setEnabled(False)
        self.preview.setCursor(Qt.CursorShape.ArrowCursor)
        top.addWidget(self.preview)
        kind, what = psrc.source_icon(s.key)
        self.choices: dict[str, _IconChoice] = {}
        for name in psrc.ICON_KEYS:
            c = _IconChoice(name, 36, selected=(kind == "builtin" and what == name), tip=tr(ICON_NAMES[name]))
            c.setEnabled(writable)
            c.clicked.connect(lambda _c=False, n=name: mgr.win.set_source_icon(s.key, n))
            top.addWidget(c)
            self.choices[name] = c
        top.addStretch(1)
        lay.addLayout(top)
        bottom = QHBoxLayout()
        bottom.setSpacing(px(8))
        self.hint = Text(tr("PNG, JPEG, SVG or ICO, up to {n} MB. A copy is kept in moum player's own folder.",
                            n=source_icons.MAX_MB), 12, 500, "MUTE")
        bottom.addWidget(self.hint, 1)
        self.choose_btn = _small(tr("Choose image…"), tr("Use an image of your own as this source's icon."), 14)
        self.reset_btn = _small(tr("Remove icon"), tr("Go back to the default icon for this source."), 14)
        self.choose_btn.setEnabled(writable)
        self.reset_btn.setEnabled(writable and bool(s.icon))
        self.choose_btn.clicked.connect(self.choose_image)
        self.reset_btn.clicked.connect(lambda: mgr.win.set_source_icon(s.key, None))
        bottom.addWidget(self.choose_btn)
        bottom.addWidget(self.reset_btn)
        lay.addLayout(bottom)

    def choose_image(self) -> None:
        path, _f = QFileDialog.getOpenFileName(self, tr("Choose an icon image"), "",
                                               tr("Images") + f" ({source_icons.FILE_FILTER})")
        if path:
            self.mgr.win.set_source_icon_image(self.src.key, path)

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("RAISED"))
        p.drawRoundedRect(QRectF(self.rect()), pxf(12), pxf(12))


class _SourceRow(QWidget):
    def __init__(self, mgr: "SourcesManager", s: psrc.Source, n_songs: int, first: bool, last: bool, writable: bool):
        super().__init__()
        self.mgr, self.src = mgr, s
        self.setFixedHeight(px(44))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(14), 0, px(8), 0)
        lay.setSpacing(px(6))
        label = psrc.source_label(s.key)
        self.icon_btn = _IconChoice(None, 32, s.key, tip=tr("Change the icon of {source}", source=label))
        self.icon_btn.clicked.connect(lambda: mgr.toggle_picker(s.key))
        lay.addWidget(self.icon_btn)
        self.name = Text(label, 14, 600, "MUTE" if s.hidden else "INK")
        self.name.setToolTip(plain_tip(label))
        lay.addWidget(self.name, 1)
        self.edit = field(label)
        self.edit.setFixedHeight(px(34))
        self.edit.setMaxLength(psrc.MAX_NAME)
        self.edit.hide()
        self.edit.returnPressed.connect(self._commit_rename)
        lay.addWidget(self.edit, 1)
        note = tr("hidden") if s.hidden else (tr("built-in") if s.builtin else "")
        self.count = Text(("  ·  ".join(x for x in (note, trn("{n} song", "{n} songs", n_songs)) if x)), 12, 600, "MUTE")
        lay.addWidget(self.count)
        self.up = _small("↑", tr("Move up"), 10)
        self.down = _small("↓", tr("Move down"), 10)
        self.hide_btn = _small(tr("Show") if s.hidden else tr("Hide"),
                               tr("Show this source in the sidebar and in Edit properties.") if s.hidden else
                               tr("Hide this source from the sidebar and from Edit properties. Its songs keep it."))
        self.rename_btn = _small(tr("Rename"), tr("Rename") if not s.builtin else
                                 tr("The names of the built-in sources cannot be changed."))
        self.delete_btn = _small(tr("Delete"), tr("Delete") if not s.builtin else
                                 tr("Built-in sources cannot be deleted. Hide it instead."))
        self.up.setEnabled(writable and not first)
        self.down.setEnabled(writable and not last)
        self.hide_btn.setEnabled(writable)
        self.rename_btn.setEnabled(writable and not s.builtin)
        self.delete_btn.setEnabled(writable and not s.builtin)
        for b in (self.up, self.down, self.hide_btn, self.rename_btn, self.delete_btn):
            lay.addWidget(b)
        self.up.clicked.connect(lambda: mgr.win.move_source(s.key, -1))
        self.down.clicked.connect(lambda: mgr.win.move_source(s.key, 1))
        self.hide_btn.clicked.connect(lambda: mgr.win.set_source_hidden(s.key, not s.hidden))
        self.rename_btn.clicked.connect(self.begin_rename)
        self.delete_btn.clicked.connect(lambda: mgr.delete_clicked(s.key, self.delete_btn))
        self.setAccessibleName(label)

    def begin_rename(self) -> None:
        self.name.hide()
        self.edit.show()
        self.edit.setText(self.src.name)
        self.edit.setFocus()
        self.edit.selectAll()

    def _commit_rename(self) -> None:
        self.mgr.win.rename_source(self.src.key, self.edit.text())

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("RAISED"))
        p.drawRoundedRect(QRectF(self.rect()), pxf(12), pxf(12))


class SourcesManager(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.rows: dict[str, _SourceRow] = {}
        writable = win.pdb.writable
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, px(4), 0, 0)
        lay.setSpacing(px(6))
        srcs = psrc.all_sources()
        counts = win.source_counts()
        self.pickers: dict[str, _IconPicker] = {}
        self.open_key = getattr(win, "_icon_picker_key", None)       # stays open while the page is rebuilt
        if self.open_key not in {s.key for s in srcs}:
            self.open_key = None
        for i, s in enumerate(srcs):
            r = _SourceRow(self, s, counts.get(s.key, 0), i == 0, i == len(srcs) - 1, writable)
            lay.addWidget(r)
            self.rows[s.key] = r
            pk = _IconPicker(self, s, writable)
            pk.setVisible(s.key == self.open_key)
            lay.addWidget(pk)
            self.pickers[s.key] = pk
        add = QHBoxLayout()
        add.setContentsMargins(0, px(4), 0, 0)
        add.setSpacing(px(8))
        self.add_edit = field("")
        self.add_edit.setPlaceholderText(tr("New source name"))
        self.add_edit.setAccessibleName(tr("New source name"))
        self.add_edit.setMaxLength(psrc.MAX_NAME)
        self.add_edit.setEnabled(writable)
        self.add_btn = PillButton(tr("Add"), 40, (20, 20), "INK", "PAPER", hover="bright", size=13)
        self.add_btn.setEnabled(writable)
        self.add_edit.returnPressed.connect(self.add_clicked)
        self.add_btn.clicked.connect(self.add_clicked)
        add.addWidget(self.add_edit, 1)
        add.addWidget(self.add_btn)
        lay.addLayout(add)

    def toggle_picker(self, key: str) -> None:
        """The icon button of a row: open its picker (one at a time) or close it."""
        self.open_key = None if self.open_key == key else key
        self.win._icon_picker_key = self.open_key
        for k, pk in self.pickers.items():
            pk.setVisible(k == self.open_key)

    def add_clicked(self) -> None:
        name = self.add_edit.text()
        if name.strip():
            self.win.add_source_ui(name)

    def delete_clicked(self, key: str, anchor: QWidget | None = None) -> None:
        """Delete: at once when no song has the source, otherwise ask where its songs go."""
        n = self.win.pdb.source_usage(key)
        if n == 0:
            self.win.delete_source(key, None)
            return
        m = PopupMenu("context", self, min_width=240)
        add_action(m, trn("Move {n} song to…", "Move {n} songs to…", n), enabled=False)
        for s in psrc.all_sources():
            if s.key != key:
                add_action(m, psrc.source_label(s.key), lambda _c=False, k=s.key: self.win.delete_source(key, k))
        add_action(m, tr("No source"), lambda _c=False: self.win.delete_source(key, None))
        m.adjustSize()
        a = anchor or self
        g = a.mapToGlobal(a.rect().bottomRight())
        m.popup_at(QPoint(g.x() - px(240), g.y()))
        self._menu = m
