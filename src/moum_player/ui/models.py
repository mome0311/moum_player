"""Qt table models over the in-memory library (rows are read lazily, so 20k tracks cost nothing)."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor

from ..audio.sources import can_play
from ..library.models import AlbumInfo, ArtistInfo, Playlist, Track
from . import theme
from .i18n import tr

TRACK_COLUMNS = [  # (header, sort key or None, right-aligned)
    ("#", None, True), ("Title", "title", False), ("Artist", "artist", False), ("Album", "album", False),
    ("Time", "duration", True), ("Year", "year", True), ("BPM", "bpm", True), ("Added", "added", False),
]


def fmt_time(sec: float) -> str:
    sec = max(0, int(round(sec or 0)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class TrackModel(QAbstractTableModel):
    def __init__(self, tracks: list[Track] | None = None):
        super().__init__()
        self.tracks: list[Track] = tracks or []
        self.numbered = False        # show list position instead of the tag track number
        self._playable: dict[str, bool] = {}
        self.current_id: int | None = None

    def set_tracks(self, tracks: list[Track]) -> None:
        self.beginResetModel()
        self.tracks = tracks
        self.endResetModel()

    def set_current(self, track_id: int | None) -> None:
        self.current_id = track_id
        if self.tracks:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.tracks) - 1, len(TRACK_COLUMNS) - 1))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.tracks)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(TRACK_COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return TRACK_COLUMNS[section][0]
        return None

    def is_playable(self, path: str) -> bool:
        ext = path[path.rfind("."):].lower() if "." in path else ""
        if ext not in self._playable:
            self._playable[ext] = can_play("x" + ext)
        return self._playable[ext]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        t = self.tracks[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return index.row() + 1 if self.numbered else (t.track_number or "")
            if col == 1:
                return t.display_title
            if col == 2:
                return t.artist
            if col == 3:
                return t.album
            if col == 4:
                return fmt_time(t.duration)
            if col == 5:
                return t.year or ""
            if col == 6:
                return f"{t.bpm:.0f}" if t.bpm else ""
            if col == 7:
                return t.added_at[:10]
        elif role == Qt.ItemDataRole.TextAlignmentRole:
            right = TRACK_COLUMNS[col][2]
            return int((Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft)
                       | Qt.AlignmentFlag.AlignVCenter)
        elif role == Qt.ItemDataRole.ForegroundRole:
            if t.id == self.current_id:
                return QColor(theme.ACCENT)
            if not self.is_playable(t.path):
                return QColor(theme.SOFT)
        elif role == Qt.ItemDataRole.ToolTipRole and not self.is_playable(t.path):
            return tr("This format needs ffmpeg, which was not found, so it cannot be played.")
        return None


GROUP_COLUMNS = {
    "albums": ["Album", "Artist", "Year", "Tracks", "Time"],
    "artists": ["Artist", "Albums", "Tracks"],
    "playlists": ["Playlist", "Tracks"],
}


class GroupModel(QAbstractTableModel):
    """Albums / artists / playlists. Rows are AlbumInfo, ArtistInfo or Playlist."""

    def __init__(self, kind: str):
        super().__init__()
        self.kind = kind
        self.rows: list = []
        self.counts: list[int] | None = None   # per-row override (tracks matching the search)

    def set_rows(self, rows: list, counts: list[int] | None = None) -> None:
        self.beginResetModel()
        self.rows, self.counts = rows, counts
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(GROUP_COLUMNS[self.kind])

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return GROUP_COLUMNS[self.kind][section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        r, c = self.rows[index.row()], index.column()
        n = self.counts[index.row()] if self.counts else (
            len(r.tracks) if hasattr(r, "tracks") else len(r.track_ids))
        if role == Qt.ItemDataRole.DisplayRole:
            if self.kind == "albums":
                a: AlbumInfo = r
                return [a.name or tr("(No album)"), a.artist, a.year or "", n, fmt_time(a.duration)][c]
            if self.kind == "artists":
                b: ArtistInfo = r
                return [b.name or tr("(Unknown artist)"), b.album_count, n][c]
            p: Playlist = r
            return [p.name, n][c]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            right = (self.kind == "albums" and c >= 2) or (self.kind == "artists" and c >= 1) \
                or (self.kind == "playlists" and c == 1)
            return int((Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft)
                       | Qt.AlignmentFlag.AlignVCenter)
        return None
