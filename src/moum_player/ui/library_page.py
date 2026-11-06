"""The list area: header row (back, two-line heading, filter chip, search, Columns or Grid / List),
the noDb / locked banner, and the --paper panel holding one of: song list, grid, album detail,
"No music yet", "No results"."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRectF, QSizeF, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from . import theme
from .grid import GridView
from .i18n import tr
from .shadow import paint_shadow
from .shell import ArtView
from .song_list import SongPanel
from .theme import px, pxf
from .widgets import Banner, Chip, Heading, IconButton, PillButton, SearchBox, Segmented, Text, Tile, painter


class AlbumHero(QWidget):
    """Album detail top: 232 px cover (radius 20, shadow) | kicker, 48 px two-line title, meta,
    Play / Shuffle / … (grid 232 | 1fr, gap 32, padding 28 28 16)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(28), px(28), px(28), px(16))
        lay.setSpacing(px(32))
        self.art = ArtView(232, 20, 44, corner=True, pad=18)
        lay.addWidget(self.art, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(px(14))
        col.addStretch(1)
        self.kicker = Text("", 12, 700, "MUTE", spacing_em=0.08, upper=True)
        col.addWidget(self.kicker)
        self.heading = Heading("", "", 48, 1.0, -0.03)
        col.addWidget(self.heading)
        self.meta = Text("", 14, 600, "MUTE", tnum=True)
        col.addWidget(self.meta)
        btns = QHBoxLayout()
        btns.setSpacing(px(8))
        btns.setContentsMargins(0, px(4), 0, 0)
        self.play_btn = PillButton("Play", 44, (18, 22), "ACC", "ACC_INK", hover="bright", size=14, glyph="play")
        self.shuffle_btn = PillButton("Shuffle", 44, (16, 20), "TILE", "INK", hover="RAISED", size=14,
                                      glyph="shuffle")
        self.more_btn = _MoreButton()
        btns.addWidget(self.play_btn)
        btns.addWidget(self.shuffle_btn)
        btns.addWidget(self.more_btn)
        btns.addStretch(1)
        col.addLayout(btns)
        lay.addLayout(col, 1)
        self.setFixedHeight(px(28) + px(232) + px(16))

    def set_album(self, name: str, artist: str, kicker: str, meta: str, art_path: str | None) -> None:
        self.kicker.setText(kicker)
        self.heading.set_lines(name, artist)
        self.meta.setText(meta)
        self.art.set_art(name, art_path)


class _MoreButton(IconButton):
    """44 px --tile circle with three 4 px dots."""

    def __init__(self):
        super().__init__("", 44, 0, "tile", "More")

    def paintEvent(self, e):
        super().paintEvent(e)
        p = painter(self)
        d, g = pxf(4), pxf(3)
        c = QRectF(self.rect()).center()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.qc("INK"))
        for i in (-1, 0, 1):
            p.drawEllipse(QRectF(c.x() + i * (d + g) - d / 2, c.y() - d / 2, d, d))


class AlbumPage(QWidget):
    """Hero + the album's song list (Album column hidden, # = track number, fixed order). Paints
    the cover's shadow under its children, so it can spill over the list header like the CSS."""

    def __init__(self, cols: dict, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.hero = AlbumHero()
        lay.addWidget(self.hero)
        self.songs = SongPanel(cols, album_mode=True)
        self.songs.view.tmodel.numbered = False
        self.songs.header.sortable = False
        lay.addWidget(self.songs, 1)

    def paintEvent(self, e):
        p = painter(self)
        a = self.hero.art
        r = QRectF(QPointF(a.mapTo(self, QPoint(0, 0))), QSizeF(a.size()))
        y, blur, rgba = theme.SHADOW_ART
        paint_shadow(p, r, pxf(20), (pxf(y), pxf(blur), rgba))


class EmptyState(QWidget):
    """"No music yet / Your library is empty" + text + Add folder… / Import from moum deck."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(64), 0, px(64), 0)
        lay.setSpacing(px(16))
        lay.addStretch(1)
        disc = _Disc()
        lay.addWidget(disc)
        lay.addWidget(Heading("No music yet", "Your library is empty", 36, 1.02, -0.025))
        self.text = _para(tr("Add a folder or import from moum deck to start listening."))
        lay.addWidget(self.text)
        row = QHBoxLayout()
        row.setSpacing(px(8))
        self.add_btn = PillButton("Add folder…", 44, (22, 22), "ACC", "ACC_INK", hover="bright", size=14)
        self.add_btn.setAccessibleName("Add folder…")
        self.add_btn.setToolTip(tr("Choose a folder of music, or drop folders and files on the window."))
        self.import_btn = PillButton("Import from moum deck", 44, (22, 22), "TILE", "INK", hover="RAISED", size=14)
        self.import_btn.setEnabled(False)
        self.import_btn.setToolTip(tr("Not available yet: importing from moum deck comes in a later stage of "
                                      "moum player."))
        for b in (self.add_btn, self.import_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)


class _Disc(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(px(88), px(88))

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.qc("TILE"))
        p.drawEllipse(QRectF(self.rect()))
        d = pxf(28)
        p.setBrush(theme.qc("PAPER"))
        p.drawEllipse(QRectF((self.width() - d) / 2, (self.height() - d) / 2, d, d))


def _para(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setFont(theme.font(16, 500))
    lab.setMaximumWidth(px(520))
    lab.setStyleSheet(f"color: {theme.MUTE}; background: transparent;")
    lab.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    return lab


class ZeroState(QWidget):
    """"No results / “query”" + hint + Clear search."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(64), 0, px(64), 0)
        lay.setSpacing(px(14))
        lay.addStretch(1)
        self.heading = Heading("No results", "", 32, 1.02, -0.025)
        lay.addWidget(self.heading)
        lay.addWidget(_para(tr("Check the spelling, or search by artist, album or key.")))
        row = QHBoxLayout()
        self.clear_btn = PillButton("Clear search", 40, (20, 20), "INK", "PAPER", hover=None, size=14)
        row.addWidget(self.clear_btn)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)

    def set_query(self, q: str) -> None:
        self.heading.set_lines("No results", f"“{q}”")


class LibraryPage(QWidget):
    back_clicked = Signal()
    columns_clicked = Signal()
    grid_mode_changed = Signal(str)
    chip_closed = Signal()

    PAGES = ("songs", "grid", "album", "empty", "zero")

    def __init__(self, cols: dict, grid_mode: str, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(12))

        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(px(4), px(4), px(4), 0)
        hl.setSpacing(px(12))
        self.back_btn = IconButton("back", 40, 18, "tile", "Back to albums")
        hl.addWidget(self.back_btn)
        self.heading = Heading("Songs", "", 30, 1.02, -0.025)
        self.heading.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        hl.addWidget(self.heading, 0)
        hl.addStretch(1)
        self.chip = Chip("")
        hl.addWidget(self.chip)
        self.search_box = SearchBox(tr("Search songs, artists, albums, key"))
        self.search_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        hl.addWidget(self.search_box, 0)
        self.columns_btn = PillButton("Columns", 40, (16, 16), "TILE", "INK", hover="RAISED", size=13)
        hl.addWidget(self.columns_btn)
        self.seg = Segmented([("grid", "Grid"), ("list", "List")], grid_mode)
        hl.addWidget(self.seg)
        lay.addWidget(head)
        self.head = head

        self.banner = Banner()
        self.banner.hide()
        lay.addWidget(self.banner)

        self.panel = Tile("PAPER", 24)
        pl = QVBoxLayout(self.panel)
        pl.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        self.stack.setObjectName("bare")
        pl.addWidget(self.stack)
        self.songs = SongPanel(cols)
        self.grid = GridView(grid_mode)
        self.album = AlbumPage(cols)
        self.empty = EmptyState()
        self.zero = ZeroState()
        for w in (self.songs, self.grid, self.album, self.empty, self.zero):
            self.stack.addWidget(w)
        lay.addWidget(self.panel, 1)

        self.back_btn.clicked.connect(self.back_clicked)
        self.columns_btn.clicked.connect(self.columns_clicked)
        self.seg.changed.connect(self.grid_mode_changed)
        self.chip.clicked.connect(self.chip_closed)

    def show_page(self, name: str) -> None:
        self.stack.setCurrentIndex(self.PAGES.index(name))

    def page(self) -> str:
        return self.PAGES[self.stack.currentIndex()]

    def set_header(self, title: str, sub: str, back: bool, chip: str | None, songs_like: bool, grid_like: bool) -> None:
        self.heading.set_lines(title, sub)
        self.back_btn.setVisible(back)
        self.chip.setVisible(bool(chip))
        if chip:
            self.chip.setText(chip)
            self.chip.updateGeometry()
        self.columns_btn.setVisible(songs_like)
        self.seg.setVisible(grid_like)

