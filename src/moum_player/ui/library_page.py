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
from .widgets import Banner, Chip, Heading, IconButton, PillButton, SearchBox, Segmented, Text, Tile, painter, wrap_label


# Albums grid order: key -> label
ALBUM_SORTS = {"new": "Newest first", "old": "Oldest first", "az": "Name (A–Z)", "artist": "Artist (A–Z)",
               "year": "Year (newest first)", "year_old": "Year (oldest first)"}   # English keys: shown via tr()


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
        self.play_btn = PillButton(tr("Play"), 44, (18, 22), "ACC", "ACC_INK", hover="bright", size=14, glyph="play")
        self.shuffle_btn = PillButton(tr("Shuffle"), 44, (16, 20), "TILE", "INK", hover="RAISED", size=14,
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
        super().__init__("", 44, 0, "tile", tr("More"))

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
    """"No music yet / Your library is empty" + text + Add folder… (the main button) / Add files… / Import CD… /
    drop music on the window; songs of moum deck show by themselves when it is connected."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(64), 0, px(64), 0)
        lay.setSpacing(px(16))
        lay.addStretch(1)
        disc = _Disc()
        lay.addWidget(disc)
        lay.addWidget(Heading(tr("No music yet"), tr("Your library is empty"), 36, 1.02, -0.025))
        self.text = _para(tr("Add a folder or some files, import a CD, or just drop your music on this window to get started."))
        lay.addWidget(self.text)
        row = QHBoxLayout()
        row.setSpacing(px(8))
        self.add_btn = PillButton(tr("Add folder…"), 44, (22, 22), "ACC", "ACC_INK", hover="bright", size=14)
        self.add_btn.setAccessibleName(tr("Add folder…"))
        self.add_btn.setToolTip(tr("Choose a folder of music, or drop folders and files on the window."))
        self.files_btn = PillButton(tr("Add files…"), 44, (22, 22), "TILE", "INK", hover="RAISED", size=14)
        self.files_btn.setAccessibleName(tr("Add files…"))
        self.cd_btn = PillButton(tr("Import CD…"), 44, (22, 22), "TILE", "INK", hover="RAISED", size=14)
        self.cd_btn.setAccessibleName(tr("Import CD…"))
        self.cd_btn.setToolTip(tr("Read a CD in this computer's drive into the library."))
        for b in (self.add_btn, self.files_btn, self.cd_btn):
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
    lab = wrap_label(text, 16, 500, "MUTE")
    lab.setMaximumWidth(px(520))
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
        self.heading = Heading(tr("No results"), "", 32, 1.02, -0.025)
        lay.addWidget(self.heading)
        lay.addWidget(_para(tr("Check the spelling, or search by artist, album or key.")))
        row = QHBoxLayout()
        self.clear_btn = PillButton(tr("Clear search"), 40, (20, 20), "INK", "PAPER", hover=None, size=14)
        row.addWidget(self.clear_btn)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)

    def set_query(self, q: str) -> None:
        self.heading.set_lines(tr("No results"), f"“{q}”")


class LibraryPage(QWidget):
    back_clicked = Signal()
    columns_clicked = Signal()
    grid_mode_changed = Signal(str)
    chip_closed = Signal()
    scope_changed = Signal(str)
    album_sort_clicked = Signal()
    new_playlist_clicked = Signal()
    genre_clicked = Signal()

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
        self.back_btn = IconButton("back", 40, 18, "tile", tr("Back to albums"))
        hl.addWidget(self.back_btn)
        self.heading = Heading(tr("Songs"), "", 30, 1.02, -0.025)
        self.heading.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.heading.keep_px = 260        # the title and count stay readable; the controls beside it shrink first
        hl.addWidget(self.heading, 0)
        hl.addStretch(1)
        self.chip = Chip("")
        hl.addWidget(self.chip)
        self.search_box = SearchBox(tr("Search songs, artists, albums, key"), short_placeholder=tr("Search"))
        self.search_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        hl.addWidget(self.search_box, 0)
        # SOURCES: what the source's songs are shown as (Songs / Albums / Artists)
        self.scope_seg = Segmented([("songs", tr("Songs")), ("albums", tr("Albums")), ("artists", tr("Artists"))], "songs")
        self.scope_seg.hide()
        hl.addWidget(self.scope_seg)
        # Albums grid order (newest added / oldest added / name): a pill opening a small menu
        self.album_sort_btn = PillButton(tr(ALBUM_SORTS["new"]), 40, (16, 14), "TILE", "INK", hover="RAISED",
                                         size=13)
        self.album_sort_btn.setToolTip(tr("Order of the albums: by date added, name, artist or year"))
        self.album_sort_btn.hide()
        hl.addWidget(self.album_sort_btn)
        # the Playlists page: make one of your own (also Ctrl N, and in the sidebar)
        self.new_playlist_btn = PillButton(tr("New playlist"), 40, (16, 16), "ACC", "ACC_INK", hover="bright",
                                           size=13)
        self.new_playlist_btn.setToolTip(tr("Make a playlist of your own. Ctrl N"))
        self.new_playlist_btn.hide()
        hl.addWidget(self.new_playlist_btn)
        self.genre_btn = PillButton(tr("Genre"), 40, (16, 16), "TILE", "INK", hover="RAISED", size=13)
        self.genre_btn.setToolTip(tr("Show only the songs of one genre."))
        self.genre_btn.hide()
        hl.addWidget(self.genre_btn)
        self.columns_btn = PillButton(tr("Columns"), 40, (16, 16), "TILE", "INK", hover="RAISED", size=13)
        hl.addWidget(self.columns_btn)
        self.seg = Segmented([("grid", tr("Grid")), ("list", tr("List"))], grid_mode)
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
        self.genre_btn.clicked.connect(self.genre_clicked)
        self.seg.changed.connect(self.grid_mode_changed)
        self.scope_seg.changed.connect(self.scope_changed)
        self.album_sort_btn.clicked.connect(self.album_sort_clicked)
        self.new_playlist_btn.clicked.connect(self.new_playlist_clicked)
        self.chip.clicked.connect(self.chip_closed)

    def show_page(self, name: str) -> None:
        self.stack.setCurrentIndex(self.PAGES.index(name))

    def page(self) -> str:
        return self.PAGES[self.stack.currentIndex()]

    def set_header(self, title: str, sub: str, back: bool, chip: str | None, songs_like: bool, grid_like: bool,
                   heading: bool = True) -> None:
        """`heading` False: only the back button on the left (an album's own page has its name in the hero)."""
        self.heading.set_lines(title, sub)
        self.heading.setVisible(heading)
        self.back_btn.setVisible(back)
        self.chip.setVisible(bool(chip))
        if chip:
            self.chip.setText(chip)
            self.chip.updateGeometry()
        self.columns_btn.setVisible(songs_like)
        self.seg.setVisible(grid_like)

    def set_genre_button(self, on: bool, picked: str = "") -> None:
        """The Genre pill on the Songs page: its label says the genre shown, if one is."""
        self.genre_btn.setVisible(bool(on))
        self.genre_btn.setText(picked or tr("Genre"))
        self.genre_btn.updateGeometry()

    def set_new_playlist(self, on: bool) -> None:
        self.new_playlist_btn.setVisible(bool(on))

    def set_album_sort(self, order: str | None) -> None:
        """The album order button: shown (saying `order`) while albums are shown as cards."""
        self.album_sort_btn.setVisible(order is not None)
        if order is not None:
            self.album_sort_btn.setText(tr(ALBUM_SORTS[order]))
            self.album_sort_btn.updateGeometry()

    def set_scope(self, view: str | None) -> None:
        """The Songs / Albums / Artists switch: shown (with `view` picked) on a SOURCES page only."""
        self.scope_seg.setVisible(view is not None)
        if view is not None and self.scope_seg.current != view:
            self.scope_seg.set_current(view)

