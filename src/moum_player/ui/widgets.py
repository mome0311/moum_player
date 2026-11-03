from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QMenu, QSlider, QStyle, QStyleOptionSlider, QTableView

from ..library.models import Track
from .i18n import tr
from .models import TRACK_COLUMNS, TrackModel


class ClickSlider(QSlider):
    """A slider whose groove jumps to the clicked position."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def _set_from_x(self, x: float) -> None:
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        groove = self.style().subControlRect(QStyle.ComplexControl.CC_Slider, opt,
                                             QStyle.SubControl.SC_SliderGroove, self)
        span = max(1, groove.width() - 12)
        self.setValue(QStyle.sliderValueFromPosition(self.minimum(), self.maximum(),
                                                     int(x - groove.x() - 6), span))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self._set_from_x(e.position().x())
            e.accept()
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self._set_from_x(e.position().x())
            e.accept()

    def mouseReleaseEvent(self, e):
        if self.isSliderDown():
            self.setSliderDown(False)
            e.accept()


class TrackPane(QTableView):
    """Track table. `activated_row(row)` on double click / Enter or Play in the context menu,
    `enqueue_requested(tracks, next_up)` from the menu, `sort_changed(key, desc)` on header click."""

    activated_row = Signal(int)
    enqueue_requested = Signal(list, bool)
    sort_changed = Signal(str, bool)

    def __init__(self, model: TrackModel | None = None, parent=None):
        super().__init__(parent)
        self.tmodel = model or TrackModel()
        self.setModel(self.tmodel)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(28)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        h = self.horizontalHeader()
        h.setSectionsClickable(True)
        h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for col, w in enumerate((44, 280, 150, 150, 64, 56, 56, 90)):
            self.setColumnWidth(col, w)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.sectionClicked.connect(self._header_clicked)
        self.doubleClicked.connect(lambda idx: self.activated_row.emit(idx.row()))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self._sort_key: str | None = None
        self._sort_desc = False

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentIndex().isValid():
            self.activated_row.emit(self.currentIndex().row())
            return
        super().keyPressEvent(e)

    def set_sort_indicator(self, key: str | None, desc: bool) -> None:
        self._sort_key, self._sort_desc = key, desc
        h = self.horizontalHeader()
        col = next((i for i, c in enumerate(TRACK_COLUMNS) if c[1] == key), -1) if key else -1
        h.blockSignals(True)
        if col < 0:
            h.setSortIndicatorShown(False)
        else:
            h.setSortIndicatorShown(True)
            h.setSortIndicator(col, Qt.SortOrder.DescendingOrder if desc else Qt.SortOrder.AscendingOrder)
        h.blockSignals(False)

    def _header_clicked(self, col: int) -> None:
        key = TRACK_COLUMNS[col][1]
        if key is None:
            return
        desc = (not self._sort_desc) if key == self._sort_key else False
        self.set_sort_indicator(key, desc)
        self.sort_changed.emit(key, desc)

    def selected_tracks(self) -> list[Track]:
        rows = sorted({i.row() for i in self.selectionModel().selectedRows()})
        return [self.tmodel.tracks[r] for r in rows]

    def _menu(self, pos) -> None:
        tracks = self.selected_tracks()
        idx = self.indexAt(pos)
        if not tracks and idx.isValid():
            tracks = [self.tmodel.tracks[idx.row()]]
        if not tracks:
            return
        menu = QMenu(self)
        a_play = menu.addAction(tr("Play"))
        a_next = menu.addAction(tr("Play next"))
        a_add = menu.addAction(tr("Add to queue"))
        chosen = menu.exec(self.viewport().mapToGlobal(pos))
        if chosen is a_play:
            self.activated_row.emit(idx.row() if idx.isValid() else 0)
        elif chosen is a_next:
            self.enqueue_requested.emit(tracks, True)
        elif chosen is a_add:
            self.enqueue_requested.emit(tracks, False)
