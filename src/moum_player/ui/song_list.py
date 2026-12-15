"""The song list: one QListView row per track, painted whole by a delegate (radius 12 row, 2 px
--acc outline when selected, --accSoft for the playing track) with the mock-up's column grid
`36 | 2.2fr | 1.4fr | 1.4fr | 52 | 48 | 40 | 96`, gap 14, and a painted column header that sorts
on click. Rows are read lazily from the model, all the same height (uniform sizes), so 20,000
tracks scroll like 20. (Album page only: the first row of each disc of a multi-disc album is taller, for its
"Disc n" band.)"""
from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QListView, QSizePolicy, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget

from ..audio.sources import can_play
from ..library.models import Track
from ..library.overrides import format_price
from ..library.purchase_sources import source_label
from . import theme
from .artwork_cache import artwork_cache
from .i18n import tr
from .theme import px, pxf, qc
from .widgets import elide, painter, text_width

ALBUM_HEAD_H = 56                  # the album band (cover, name, year) on an artist page
HEAD_H = 34                        # the "Disc n" band (px) above the first song of a disc on an album page

# key, header, width (int = fixed px, float = fr), right-aligned, sort key (None = not sortable)
COLUMNS = (
    ("n", "#", 36, True, "number"),
    ("title", "TITLE", 2.2, False, "title"),
    ("artist", "ARTIST", 1.4, False, "artist"),
    ("album", "ALBUM", 1.4, False, "album"),
    ("genre", "GENRE", 1.0, False, "genre"),
    ("year", "YEAR", 48, True, "year"),
    ("albumartist", "ALBUM ARTIST", 1.2, False, "albumartist"),
    ("composer", "COMPOSER", 1.2, False, "composer"),
    ("comment", "COMMENT", 1.4, False, "comment"),
    ("format", "FORMAT", 64, False, "format"),
    ("time", "TIME", 52, True, "duration"),
    ("bpm", "BPM", 48, True, "bpm"),
    ("key", "KEY", 40, False, "key"),
    ("src", "SOURCE", 96, False, "source"),
    ("added", "ADDED", 84, True, "added"),
    ("label", "LABEL", 1.0, False, "label"),
    ("cat", "CAT#", 84, False, "catalog"),
    ("bought", "PURCHASED", 92, True, "purchased"),
    ("price", "PRICE", 72, True, "price"),
    ("plays", "PLAYS", 52, True, "plays"),
    ("played", "LAST PLAYED", 96, True, "played"),
    ("skips", "SKIPS", 48, True, "skips"),
    ("rating", "RATING", 76, False, "rating"),
)
OPTIONAL = ("album", "genre", "year", "albumartist", "composer", "comment", "format", "bpm", "key", "src", "added", "label", "cat", "bought", "price", "plays", "played",
            "skips", "rating")   # the Columns popover
DEFAULT_COLS = {"album": True, "genre": False, "year": False, "albumartist": False, "composer": False,
                "comment": False, "format": False, "bpm": True, "key": True, "src": False, "added": True,
                "label": False, "cat": False, "bought": False, "price": False, "plays": False, "played": False,
                "skips": False, "rating": False}
STAR_W = 14                        # one star of the RATING column (px); a click on the n-th star gives n stars
DASH = "—"


def added_date(raw: str) -> str:
    """'2024-05-06T07:08:09' / '2024-05-06 07:08:09' / '2024/5/6' -> '2024-05-06' ('' if none)."""
    s = (raw or "").strip()
    if not s:
        return ""
    head = s.replace("T", " ").split(" ", 1)[0].replace("/", "-")
    parts = head.split("-")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
    return head[:10]


def fmt_time(sec: float) -> str:
    sec = max(0, int(sec or 0))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def visible_columns(cols: dict, album_mode: bool = False) -> list[tuple]:
    out = []
    for c in COLUMNS:
        if c[0] in OPTIONAL and not cols.get(c[0], DEFAULT_COLS[c[0]]):
            continue
        if album_mode and c[0] == "album":
            continue
        out.append(c)
    return out


def layout_columns(columns: list[tuple], width: float) -> list[tuple[tuple, float, float]]:
    """CSS grid: fixed px columns, the rest shared by fr; returns (column, x, w) from x = 0."""
    gap = pxf(14)
    fixed = sum(pxf(c[2]) for c in columns if isinstance(c[2], int))
    frs = sum(c[2] for c in columns if isinstance(c[2], float))
    free = max(0.0, width - fixed - gap * (len(columns) - 1))
    out, x = [], 0.0
    for c in columns:
        w = pxf(c[2]) if isinstance(c[2], int) else (free * c[2] / frs if frs else 0.0)
        out.append((c, x, w))
        x += w + gap
    return out


def disc_headers(tracks: list[Track]) -> dict[int, int]:
    """{row: disc number} of the first song of each disc, for an album that has songs of 2 or more discs (a song
    without a disc number counts as disc 1, like the sort order). One disc or no disc numbers: {} (no header)."""
    discs = [t.disc_number or 1 for t in tracks]
    if len(set(discs)) < 2:
        return {}
    out, prev = {}, None
    for i, d in enumerate(discs):
        if d != prev:
            out[i] = d
            prev = d
    return out


def album_headers(tracks: list[Track]) -> dict[int, tuple[str, int | None, Track]]:
    """{row: (album name, year, its first song)} for the first song of each run of one album (U-17: an artist's page
    lists the songs album by album)."""
    from ..library.cache import album_key
    out, prev = {}, None
    for i, t in enumerate(tracks):
        k = album_key(t)
        if k != prev:
            yrs = [x.year for x in tracks[i:] if album_key(x) == k and x.year]
            out[i] = (t.album, min(yrs) if yrs else None, t)
            prev = k
    return out


class TrackModel(QAbstractListModel):
    """Rows = tracks. `numbered`: show the list position in # (Songs, playlists) instead of the
    tag's track number (album detail)."""

    def __init__(self, tracks: list[Track] | None = None):
        super().__init__()
        self.tracks: list[Track] = tracks or []
        self.numbered = True
        self.dim = False                 # deck DB not found: BPM / Key shown as "—" in --soft
        self.current_id: int | None = None
        self._rows: dict[int, int] | None = None
        self._playable: dict[str, bool] = {}
        self.art_path = lambda t: t.path
        self.sections = False            # album detail: a "Disc n" band above each disc of a multi-disc album
        self.disc_heads: dict[int, int] = {}
        self.album_sections = False      # an artist's page: a band (cover, album, year) above each album
        self.album_heads: dict[int, tuple[str, int | None, Track]] = {}

    def set_tracks(self, tracks: list[Track]) -> None:
        self.beginResetModel()
        self.tracks = tracks
        self._rows = None
        self.disc_heads = disc_headers(tracks) if self.sections else {}
        self.album_heads = album_headers(tracks) if self.album_sections else {}
        self.endResetModel()

    def row_of(self, track_id: int | None) -> int:
        if track_id is None:
            return -1
        if self._rows is None:
            self._rows = {t.id: i for i, t in enumerate(self.tracks)}
        return self._rows.get(track_id, -1)

    def set_current(self, track_id: int | None) -> None:
        """Mark the playing track; only the two rows that change are repainted."""
        old, self.current_id = self.current_id, track_id
        if old == track_id:
            return
        for tid in (old, track_id):
            r = self.row_of(tid)
            if r >= 0:
                i = self.index(r)
                self.dataChanged.emit(i, i)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.tracks)

    def is_playable(self, path: str) -> bool:
        ext = path[path.rfind("."):].lower() if "." in path else ""
        if ext not in self._playable:
            self._playable[ext] = can_play("x" + ext)
        return self._playable[ext]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.tracks):
            return None
        t = self.tracks[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return t.display_title
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return ", ".join(x for x in (t.display_title, t.artist, t.album, fmt_time(t.duration)) if x)
        if role == Qt.ItemDataRole.ToolTipRole and not self.is_playable(t.path):
            return tr("This format needs ffmpeg, which was not found, so it cannot be played.")
        return None


class SongDelegate(QStyledItemDelegate):
    def __init__(self, view: "SongListView"):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        m = self.view.tmodel
        extra = px(HEAD_H) if index.row() in m.disc_heads else (
            px(ALBUM_HEAD_H) if index.row() in m.album_heads else 0)
        return QSize(100, px(40) + extra)

    def _head(self, p: QPainter, rect: QRectF, text: str) -> None:
        """The band above the first song of a disc ("Disc 2"), with a
        hairline to its right."""
        font = theme.font(12, 700)
        x = rect.x() + pxf(12)
        cy = rect.y() + rect.height() / 2 + pxf(2)
        cell = QRectF(x, cy - pxf(10), pxf(200), pxf(20))
        self._text(p, cell, text, font, "MUTE", False)
        tw = text_width(text, font)
        p.setPen(QPen(qc("WELL"), max(1.0, pxf(1))))
        p.drawLine(QPointF(x + tw + pxf(12), cy), QPointF(rect.right() - pxf(12), cy))

    def _album_head(self, p: QPainter, rect: QRectF, name: str, year: int | None, t: Track, dpr: float) -> None:
        """The band above an album on an artist's page: the cover, the name and the year, a hairline below."""
        s = pxf(36)
        art = QRectF(rect.x() + pxf(12), rect.center().y() - s / 2 + pxf(2), s, s)
        self._art(p, t, art, dpr)
        tx = QRectF(art.right() + pxf(12), art.y(), rect.right() - art.right() - pxf(24), s)
        label = (name or tr("(No album)")) + (f"  ·  {year}" if year else "")
        self._text(p, tx, label, theme.font(15, 700), "INK", False)
        p.setPen(QPen(qc("WELL"), max(1.0, pxf(1))))
        p.drawLine(QPointF(rect.x() + pxf(12), rect.bottom() - pxf(2)), QPointF(rect.right() - pxf(12), rect.bottom() - pxf(2)))

    def paint(self, p: QPainter, option, index):
        view, model = self.view, self.view.tmodel
        row = index.row()
        if row >= len(model.tracks):
            return
        t = model.tracks[row]
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(option.rect).adjusted(pxf(8), 0, -pxf(8), 0)
        disc = model.disc_heads.get(row)
        head = tr("Disc {n}", n=disc) if disc is not None else None
        if head is not None:
            self._head(p, QRectF(rect.x(), rect.y(), rect.width(), pxf(HEAD_H)), head)
            rect = rect.adjusted(0, pxf(HEAD_H), 0, 0)
        ah = model.album_heads.get(row)
        if ah is not None:
            self._album_head(p, QRectF(rect.x(), rect.y(), rect.width(), pxf(ALBUM_HEAD_H)), *ah,
                             p.device().devicePixelRatioF())
            rect = rect.adjusted(0, pxf(ALBUM_HEAD_H), 0, 0)
        now = t.id == model.current_id
        sel = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        rad = pxf(12)
        focus = bool(option.state & QStyle.StateFlag.State_HasFocus) and view.hasFocus()
        bg = "ACC_SOFT" if now else ("RAISED" if hover and not sel else None)
        if bg:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc(bg))
            p.drawRoundedRect(rect, rad, rad)
        if sel:                                    # selected (review U-20): a light fill and the outline ...
            tint = QColor(qc("ACC"))
            tint.setAlpha(46)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tint)
            p.drawRoundedRect(rect, rad, rad)
        if sel or focus:                           # ... the keyboard focus alone is the outline only
            w = pxf(2) if sel else pxf(1.5)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qc("ACC"), w))
            p.drawRoundedRect(rect.adjusted(w / 2, w / 2, -w / 2, -w / 2), rad - w / 2, rad - w / 2)
        inner = rect.adjusted(pxf(12), 0, -pxf(12), 0)
        y, h = inner.y(), inner.height()
        playable = model.is_playable(t.path)
        dpr = p.device().devicePixelRatioF()
        for (c, x, w) in view.layout(inner.width()):
            key = c[0]
            cell = QRectF(inner.x() + x, y, w, h)
            if key == "n":
                if now:
                    self._eq(p, cell)
                else:
                    num = str(row + 1) if model.numbered else (str(t.track_number) if t.track_number else "")
                    self._text(p, cell, num, theme.font(13, 500, tnum=True), "MUTE", False)
            elif key == "title":
                s = pxf(28)
                art = QRectF(cell.x(), cell.center().y() - s / 2, s, s)
                self._art(p, t, art, dpr)
                tx = cell.adjusted(s + pxf(10), 0, 0, 0)
                color = "ACC" if now else ("INK" if playable else "SOFT")
                self._text(p, tx, t.display_title, theme.font(14, 700 if now else 600), color, False)
            elif key == "artist":
                self._text(p, cell, t.artist, theme.font(14, 500), "INK" if playable else "SOFT", False)
            elif key == "album":
                self._text(p, cell, t.album, theme.font(14, 500), "MUTE", False)
            elif key == "time":
                self._text(p, cell, fmt_time(t.duration), theme.font(14, 500, tnum=True), "INK", True)
            elif key == "bpm":
                # moum deck's analysis in ink; the player's provisional value fainter (and shown
                # even without deck's database)
                show = bool(t.bpm) and (t.bpm_prov or not model.dim)
                v = f"{t.bpm:.0f}" if show else DASH
                self._text(p, cell, v, theme.font(14, 500, tnum=True),
                           "SOFT" if not show else ("MUTE" if t.bpm_prov else "INK"), True)
            elif key == "key":
                show = bool(t.key) and (t.key_prov or not model.dim)
                v = t.key if show else DASH
                self._text(p, cell, v, theme.font(14, 500), "SOFT" if not show else ("MUTE" if t.key_prov else "INK"),
                           False)
            elif key == "year":
                self._text(p, cell, str(t.year) if t.year else DASH, theme.font(13, 500, tnum=True),
                           "MUTE" if t.year else "SOFT", True)
            elif key in ("genre", "albumartist", "composer", "comment", "format"):
                v = {"genre": t.genre, "albumartist": t.album_artist, "composer": t.composer,
                     "comment": " ".join((t.comment or "").split()),
                     "format": (t.file_format or "").upper()}[key]
                self._text(p, cell, v or DASH, theme.font(13, 500), "MUTE" if v else "SOFT", False)
            elif key == "src":
                name = source_label(t.source)
                self._text(p, cell, name or DASH, theme.font(13, 500), "MUTE" if name else "SOFT", False)
            elif key == "added":
                d = added_date(t.added_at)
                self._text(p, cell, d or DASH, theme.font(13, 500, tnum=True), "MUTE" if d else "SOFT", True)
            elif key in ("label", "cat"):
                v = t.label if key == "label" else t.catalog_no
                self._text(p, cell, v or DASH, theme.font(13, 500), "MUTE" if v else "SOFT", False)
            elif key == "bought":
                d = t.purchase_date
                self._text(p, cell, d or DASH, theme.font(13, 500, tnum=True), "MUTE" if d else "SOFT", True)
            elif key == "price":
                v = format_price(t.price, t.currency)
                self._text(p, cell, v or DASH, theme.font(13, 500, tnum=True), "MUTE" if v else "SOFT", True)
            elif key in ("plays", "skips"):
                n = t.play_count if key == "plays" else t.skip_count
                self._text(p, cell, str(n) if n else DASH, theme.font(13, 500, tnum=True), "MUTE" if n else "SOFT",
                           True)
            elif key == "played":
                d = added_date(t.last_played_at)
                self._text(p, cell, d or DASH, theme.font(13, 500, tnum=True), "MUTE" if d else "SOFT", True)
            elif key == "rating":
                self._stars(p, cell, int(t.rating or 0), sel or hover)
        p.restore()

    @staticmethod
    def _stars(p: QPainter, cell: QRectF, n: int, show_empty: bool) -> None:
        """n filled stars (--acc); the empty ones only on the hovered / selected row (click to rate), else a dash."""
        if not n and not show_empty:
            SongDelegate._text(p, cell, DASH, theme.font(13, 500), "SOFT", False)
            return
        f = theme.font(13, 600)
        p.setFont(f)
        w = pxf(STAR_W)
        for i in range(5):
            r = QRectF(cell.x() + i * w, cell.y(), w, cell.height())
            if r.right() > cell.right() + 0.5:
                break
            if i < n:
                p.setPen(qc("ACC"))
                p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), "★")
            elif show_empty:
                p.setPen(qc("SOFT"))
                p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), "☆")

    @staticmethod
    def _text(p: QPainter, cell: QRectF, text: str, font, color: str, right: bool) -> None:
        p.setFont(font)
        p.setPen(qc(color))
        align = (Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter
        p.drawText(cell, int(align), elide(text, font, cell.width()))

    @staticmethod
    def _eq(p: QPainter, cell: QRectF) -> None:
        """Three --acc bars (60 / 100 / 40 % of 13 px) in place of the number."""
        bw, gap, hh = pxf(3), pxf(2), pxf(13)
        base = cell.center().y() + hh / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("ACC"))
        for i, f in enumerate((0.6, 1.0, 0.4)):
            bh = hh * f
            p.drawRoundedRect(QRectF(cell.x() + i * (bw + gap), base - bh, bw, bh), pxf(1), pxf(1))

    def _art(self, p: QPainter, t: Track, r: QRectF, dpr: float) -> None:
        size = int(round(r.width()))
        cache = artwork_cache()
        path = self.view.tmodel.art_path(t)
        pm = cache.pixmap(path, size, pxf(7), False, dpr)
        if pm is None:
            pm = cache.placeholder(t.album or t.display_title, size, pxf(7), False, dpr, font_px=pxf(10),
                                   text_alpha=0.85)
        p.drawPixmap(r, pm, QRectF(pm.rect()))


class SongListView(QListView):
    """The rows. Signals: `activated_row(row)` (double click / Enter / Play), `enqueue_requested(
    tracks, next_up)` (context menu), `layout_changed` (column geometry, for the header)."""

    activated_row = Signal(int)
    enqueue_requested = Signal(list, bool)
    menu_requested = Signal(list, int, QPoint)
    remove_requested = Signal(list)
    stars_clicked = Signal(object, int)            # (track, stars): a click in the RATING column
    layout_changed = Signal()

    def __init__(self, cols: dict | None = None, album_mode: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("bare")
        self.tmodel = TrackModel()
        self.tmodel.sections = album_mode
        self.setModel(self.tmodel)
        self.album_mode = album_mode
        self.cols = dict(cols or DEFAULT_COLS)
        self.setItemDelegate(SongDelegate(self))
        self.setUniformItemSizes(not album_mode)       # an album page has taller rows where a disc starts
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(px(40))
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setViewportMargins(0, 0, 0, px(8))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.doubleClicked.connect(lambda idx: self.activated_row.emit(idx.row()))
        self._cols_cache: tuple | None = None
        self._repaint = QTimer(self)
        self._repaint.setSingleShot(True)
        self._repaint.setInterval(30)
        self._repaint.timeout.connect(self.viewport().update)
        artwork_cache().ready.connect(self._art_ready)
        self.setAccessibleName(tr("Songs"))

    def set_tracks(self, tracks: list[Track]) -> None:
        self.setUniformItemSizes(not (self.album_mode or self.tmodel.album_sections))
        self.tmodel.set_tracks(tracks)

    def _art_ready(self, _path: str) -> None:
        if not self._repaint.isActive():
            self._repaint.start()

    def set_cols(self, cols: dict) -> None:
        self.cols = dict(cols)
        self._cols_cache = None
        self.layout_changed.emit()
        self.viewport().update()

    def columns(self) -> list[tuple]:
        return visible_columns(self.cols, self.album_mode)

    def layout(self, inner_width: float):
        key = (inner_width, tuple(c[0] for c in self.columns()), theme.zoom())
        if self._cols_cache is None or self._cols_cache[0] != key:
            self._cols_cache = (key, layout_columns(self.columns(), inner_width))
        return self._cols_cache[1]

    def inner_left(self) -> float:
        return pxf(8) + pxf(12)

    def inner_width(self) -> float:
        return self.viewport().width() - 2 * (pxf(8) + pxf(12))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.layout_changed.emit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentIndex().isValid():
            self.activated_row.emit(self.currentIndex().row())
            return
        if e.key() == Qt.Key.Key_Delete and e.modifiers() == Qt.KeyboardModifier.NoModifier:
            tracks = self.selected_tracks()
            if tracks:
                self.remove_requested.emit(tracks)
            return
        super().keyPressEvent(e)

    def star_at(self, pos) -> tuple[Track, int] | None:
        """(track, stars) for a click at viewport `pos` in the RATING column; a click on the star the song already
        has takes its stars away (like moum deck). None elsewhere."""
        idx = self.indexAt(pos)
        if not idx.isValid() or idx.row() >= len(self.tmodel.tracks):
            return None
        x = pos.x() - self.inner_left()
        for (c, cx, w) in self.layout(self.inner_width()):
            if c[0] == "rating" and cx <= x < cx + w:
                n = int((x - cx) // pxf(STAR_W)) + 1
                if n > 5:
                    return None
                t = self.tmodel.tracks[idx.row()]
                return t, (0 if int(t.rating or 0) == n else n)
        return None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.modifiers() == Qt.KeyboardModifier.NoModifier:
            pos = e.position().toPoint()
            hit = self.star_at(pos)
            if hit is not None:
                self.setCurrentIndex(self.indexAt(pos))
                self.stars_clicked.emit(*hit)
                e.accept()
                return
        super().mousePressEvent(e)

    def selected_tracks(self) -> list[Track]:
        rows = sorted({i.row() for i in self.selectionModel().selectedIndexes()})
        return [self.tmodel.tracks[r] for r in rows if r < len(self.tmodel.tracks)]

    def selected_rows(self) -> list[int]:
        return sorted(r for r in {i.row() for i in self.selectionModel().selectedIndexes()} if r < len(self.tmodel.tracks))

    def select_track(self, track_id: int | None) -> None:
        r = self.tmodel.row_of(track_id)
        if r >= 0:
            idx = self.tmodel.index(r)
            self.setCurrentIndex(idx)
            self.scrollTo(idx, QAbstractItemView.ScrollHint.EnsureVisible)

    def _menu(self, pos: QPoint) -> None:
        """Right click: select the row under the pointer (unless it is part of the selection) and
        ask the window for the context menu (`menu_requested(tracks, row, global pos)`)."""
        idx = self.indexAt(pos)
        tracks = self.selected_tracks()
        if idx.isValid() and (not tracks or self.tmodel.tracks[idx.row()] not in tracks):
            self.setCurrentIndex(idx)
            tracks = [self.tmodel.tracks[idx.row()]]
        if not tracks:
            return
        row = idx.row() if idx.isValid() else self.tmodel.tracks.index(tracks[0])
        self.menu_requested.emit(tracks, row, self.viewport().mapToGlobal(pos))

    def contextMenuEvent(self, e):
        # the keyboard's menu key / Shift F10: open at the current row
        if e.reason() == e.Reason.Keyboard and self.currentIndex().isValid():
            r = self.visualRect(self.currentIndex())
            self._menu(QPoint(r.x() + px(120), r.center().y()))
            return
        super().contextMenuEvent(e)


class SongHeader(QWidget):
    """Column titles (11/700, 0.05em, --mute; the sorted one --ink with ↑ / ↓). Click = sort,
    again = reverse. `sortable=False` (album detail, playlists: fixed order) shows no arrow."""

    sort_changed = Signal(str, bool)

    def __init__(self, view: SongListView, parent=None):
        super().__init__(parent)
        self.view = view
        self.sortable = True
        self.sort_key: str | None = None
        self.sort_desc = False
        self.setMouseTracking(True)
        self._hover = None
        self._labels = {c[0]: tr(c[1]) for c in COLUMNS}      # "TITLE" -> "タイトル" (the shell is rebuilt on a language change)
        f = theme.font(11, 700, 0.05)
        from PySide6.QtGui import QFontMetricsF

        self.setFixedHeight(int(round(pxf(14) + QFontMetricsF(f).height() + pxf(8))))
        view.layout_changed.connect(self.update)

    def set_sort(self, key: str | None, desc: bool) -> None:
        self.sort_key, self.sort_desc = key, desc
        self.update()

    def _cells(self):
        x0 = self.view.inner_left()
        return [(c, QRectF(x0 + x, 0, w, self.height())) for c, x, w in self.view.layout(self.view.inner_width())]

    def _hit(self, pos) -> tuple | None:
        for c, r in self._cells():
            if r.adjusted(-pxf(7), 0, pxf(7), 0).contains(pos):
                return c
        return None

    def mouseMoveEvent(self, e):
        c = self._hit(e.position()) if self.sortable else None
        key = c[0] if c and c[4] else None
        if key != self._hover:
            self._hover = key
            self.setCursor(Qt.CursorShape.PointingHandCursor if key else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self._hover = None
        self.update()

    def mousePressEvent(self, e):
        if not self.sortable:
            return
        c = self._hit(e.position())
        if c and c[4]:
            self.click_column(c[0])

    def click_column(self, col_key: str) -> None:
        c = next(x for x in COLUMNS if x[0] == col_key)
        key = c[4]
        if key is None or not self.sortable:
            return
        desc = (not self.sort_desc) if key == self.sort_key else False
        self.set_sort(key, desc)
        self.sort_changed.emit(key, desc)

    def paintEvent(self, e):
        p = painter(self)
        f = theme.font(11, 700, 0.05)
        p.setFont(f)
        for c, r in self._cells():
            label = self._labels[c[0]]
            on = self.sortable and c[4] is not None and c[4] == self.sort_key
            if on:
                label += " ↓" if self.sort_desc else " ↑"
            p.setPen(qc("INK" if (on or c[0] == self._hover) else "MUTE"))
            r = QRectF(r.x(), pxf(14), max(r.width(), text_width(label, f) + 1) if not c[3] else r.width(),
                       self.height() - pxf(22))
            if c[3]:
                r = QRectF(r.right() - max(r.width(), text_width(label, f) + 1), r.y(),
                           max(r.width(), text_width(label, f) + 1), r.height())
            align = (Qt.AlignmentFlag.AlignRight if c[3] else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter
            p.drawText(r, int(align), label)


class SongPanel(QWidget):
    """Header + rows, as one piece of the --paper list panel."""

    def __init__(self, cols: dict | None = None, album_mode: bool = False, parent=None):
        super().__init__(parent)
        self.view = SongListView(cols, album_mode)
        self.header = SongHeader(self.view)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.header)
        lay.addWidget(self.view, 1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)


class StarPicker(QWidget):
    """The Rating row of the song context menu: "Rating" and five stars; a click on the n-th star gives n stars (on
    the star the songs already have: no stars, like the RATING column). `stars` None = the songs differ (all hollow)."""

    picked = Signal(int)
    PICK_W = 18                                   # one star (px)

    def __init__(self, stars: int | None, enabled: bool = True, parent=None):
        super().__init__(parent)
        self.stars = stars
        self._hover: int | None = None
        self.setEnabled(enabled)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Rating"))
        self.setToolTip(tr("Click a star to rate. Click the same star again to take the stars away."))

    def sizeHint(self) -> QSize:
        return QSize(px(198), px(34))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def _inner_w(self) -> float:
        """The width that shows: a menu can give the row more width than its panel (the panel is fixed)."""
        m = self.parentWidget()
        if m is not None and hasattr(m, "panel_rect"):
            return max(0.0, min(float(self.width()), m.panel_rect().right() - px(getattr(m, "pad", 0)) - self.x()))
        return float(self.width())

    def _star_rect(self, i: int) -> QRectF:
        w = pxf(self.PICK_W)
        x0 = self._inner_w() - pxf(12) - 5 * w
        return QRectF(x0 + i * w, 0, w, self.height())

    def star_at(self, x: float) -> int | None:
        for i in range(5):
            r = self._star_rect(i)
            if r.left() <= x < r.right():
                return i + 1
        return None

    def mouseMoveEvent(self, e):
        n = self.star_at(e.position().x())
        if n != self._hover:
            self._hover = n
            self.update()

    def leaveEvent(self, e):
        self._hover = None
        self.update()

    def mouseReleaseEvent(self, e):
        n = self.star_at(e.position().x()) if e.button() == Qt.MouseButton.LeftButton else None
        if n is not None and self.isEnabled():
            self.pick(n)

    def pick(self, n: int) -> int:
        """Click on the n-th star: the stars it gives (emitted)."""
        stars = 0 if self.stars == n else n
        self.picked.emit(stars)
        return stars

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(0, 0, self._inner_w(), self.height())
        if self._hover is not None and self.isEnabled():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("RAISED"))
            p.drawRoundedRect(r, pxf(10), pxf(10))
        f = theme.font(14, 500)
        p.setFont(f)
        p.setPen(qc("INK" if self.isEnabled() else "SOFT"))
        p.drawText(r.adjusted(pxf(12), 0, 0, 0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   tr("Rating"))
        p.setFont(theme.font(15, 600))
        lit = self._hover if self._hover is not None else (self.stars or 0)
        for i in range(5):
            on = i < lit
            p.setPen(qc("ACC" if on and self.isEnabled() else "SOFT"))
            p.drawText(self._star_rect(i), int(Qt.AlignmentFlag.AlignCenter), "★" if on else "☆")
        p.end()
