"""MainWindow: playback glue."""
from __future__ import annotations

import logging
import random

from PySide6.QtCore import QPoint

from ...audio.engine import STOPPED
from ...audio.queue import QueueItem
from ...library import models as lm
from ...library.cache import album_key
from ..grid import Card
from ..i18n import tr, trn
from ..song_list import fmt_time
from ..theme import px
from ..widgets import PopupMenu, add_action

from .common import queue_item

logger = logging.getLogger(__name__)


class PlaybackMixin:
    # ==== playback glue ==========================================================================================
    def _play_from(self, tracks: list[lm.Track], row: int) -> None:
        if not tracks or not 0 <= row < len(tracks):
            return
        self._resume = None
        self.engine.set_queue([queue_item(t) for t in tracks], row, play=True)
        if self._explicit:                                 # Up next survives a new list (mock-up)
            self.engine.enqueue(self._explicit, next_up=True)
        self._after_transport_change()

    def _play_album(self, shuffle: bool) -> None:
        f = self.filter
        if not f or f[0] != "album":
            return
        a = self.cache.album_by_key(f[1])
        if a is None or not a.tracks:
            return
        self.set_shuffle(shuffle)
        self._play_from(list(a.tracks), 0 if not shuffle else random.randrange(len(a.tracks)))

    def _album_menu(self) -> None:
        f = self.filter
        if f and f[0] == "album":
            btn = self.page.album.hero.more_btn
            self._album_menu_for(f[1], btn.mapToGlobal(QPoint(0, btn.height() + px(8))))

    def _album_menu_for(self, key: str, gpos: QPoint) -> None:
        """The album menu: the album page's … button and a right-click on an album card."""
        a = self.cache.album_by_key(key)
        if a is None or not a.tracks:
            return
        m = PopupMenu("context", self, width=210, bold_first=True)
        add_action(m, tr("Play"), lambda: (self.set_shuffle(False), self._play_from(list(a.tracks), 0)))
        add_action(m, tr("Play next"), lambda: self._enqueue(list(a.tracks), True))
        add_action(m, tr("Add to queue"), lambda: self._enqueue(list(a.tracks), False))
        self._add_to_playlist_menu(m, list(a.tracks))
        m.addSeparator()
        add_action(m, tr("Edit album info…"), lambda: self.edit_album(key))
        add_action(m, tr("Change artwork…"), lambda: self.edit_album(key, pick_artwork=True))
        # one neutral label: whether the album has a cover would take reading the files, and a menu must not block
        add_action(m, tr("Find cover online…"), lambda: self.open_find_covers([key]))
        add_action(m, tr("Look up album info online…"), lambda: self.open_album_lookup([key]))
        m.addSeparator()
        add_action(m, tr("Show in folder"), lambda: self._reveal(a.tracks[0].path))
        m.popup_at(gpos)
        self._open_popup = m

    def _card_menu(self, card: Card, gpos: QPoint) -> None:
        """Right-click on a card of the Albums / Artists grid."""
        if self.overlay is not None:
            return
        kind, val = card.payload
        if kind == "pp":
            self._player_playlist_menu(val, gpos)
        elif kind == "album":
            self._album_menu_for(val, gpos)
        elif kind == "artist":
            ar = self.cache.artist_entry(val)
            ts = self.cache.sort(ar.tracks, "album", False) if ar else []
            if not ts:
                return
            m = PopupMenu("context", self, width=210, bold_first=True)
            add_action(m, tr("Play"), lambda: self._play_from(ts, 0))
            add_action(m, tr("Play next"), lambda: self._enqueue(ts, True))
            add_action(m, tr("Add to queue"), lambda: self._enqueue(ts, False))
            self._add_to_playlist_menu(m, list(ts))
            m.addSeparator()
            add_action(m, tr("Go to artist"), lambda: self.open_artist(val))
            m.popup_at(gpos)
            self._open_popup = m

    # ---- the song context menu (README "Context menu", width 210) ---------------------------------------------------
    def _song_menu(self, view, tracks: list[lm.Track], row: int, gpos: QPoint) -> None:
        """Groups (review U-3): play / the stars / go to / change the songs / the file / out of the library."""
        t = tracks[0]
        m = PopupMenu("context", self, width=210, bold_first=True)
        add_action(m, tr("Play"), lambda: self._play_from(view.tmodel.tracks, row), key_text="Enter")
        add_action(m, tr("Play next"), lambda: self._enqueue(tracks, True))
        add_action(m, tr("Add to queue"), lambda: self._enqueue(tracks, False))
        self._add_to_playlist_menu(m, tracks)
        if self.filter and self.filter[0] == "pp":
            add_action(m, tr("Remove from this playlist"), lambda: self.remove_from_player_playlist(tracks),
                       key_text="Del", enabled=self.pdb.writable)
            if len(tracks) == 1 and not self._q.strip():            # not while a search hides some songs
                add_action(m, tr("Move up in the playlist"), lambda: self.move_in_player_playlist(t, -1, row),
                           enabled=self.pdb.writable)
                add_action(m, tr("Move down in the playlist"), lambda: self.move_in_player_playlist(t, 1, row),
                           enabled=self.pdb.writable)
        m.addSeparator()
        self._stars_menu(m, tracks)
        m.addSeparator()
        add_action(m, tr("Go to album"), lambda: self.open_album(album_key(t)), enabled=bool(album_key(t)))
        add_action(m, tr("Go to artist"), lambda: self.open_artist(self.cache.artist_name_of(t)))
        m.addSeparator()
        one = len(tracks) == 1
        add_action(m, tr("Edit properties…"), lambda: self.edit_track(t) if one else self.edit_multi(tracks),
                   key_text="Ctrl I")
        if self.garbled_in(tracks):                   # only when there is something to repair
            add_action(m, tr("Fix garbled tags…"), lambda: self.open_fix_garbled(tracks))
        from ...library.tag_suggest import weak_fields
        if any(weak_fields(x) for x in tracks[:200]):   # only when some tag is missing
            add_action(m, tr("Complete missing tags…"), lambda: self.open_complete_tags(tracks))
        # album info is looked up from the album's menu and Library › (review U-26)
        add_action(m, tr("Convert…"), lambda: self.open_convert(tracks))
        m.addSeparator()
        add_action(m, tr("Show in folder"), lambda: self._reveal(t.path))
        m.addSeparator()
        on_pl = bool(self.filter and self.filter[0] == "pp")      # Del is "Remove from this playlist" up there
        add_action(m, tr("Remove from library"), lambda: self.remove_from_library(tracks, from_library=True),
                   key_text="" if on_pl else "Del")
        m.popup_at(gpos)
        self._open_popup = view._open_menu = m

    def _stars_menu(self, m, tracks: list[lm.Track]) -> None:
        """The Rating row: five stars to click (lit: the songs' stars when they all have the same). Alt 0-5 too."""
        from PySide6.QtWidgets import QWidgetAction

        from ..song_list import StarPicker

        same = {int(t.rating or 0) for t in tracks}
        picker = StarPicker(same.pop() if len(same) == 1 else None, enabled=not self._read_only_reason())
        picker.picked.connect(lambda n: (m.close(), self.set_stars(tracks, n)))
        wa = QWidgetAction(m)
        wa.setDefaultWidget(picker)
        m.addAction(wa)
        self._stars_pick = picker

    # ---- Up next (UI side, decision D4 b): explicit songs, kept right after the current one ---------------------
    def _remove_explicit_from_engine(self) -> None:
        q = self.engine.queue
        cur = q.current
        idx = sorted((i for i, it in enumerate(q.items) if any(it is e for e in self._explicit) and it is not cur),
                     reverse=True)
        for i in idx:
            self.engine.remove_from_queue(i)

    def _set_up_next(self, items: list[QueueItem]) -> None:
        """Make `items` the Up next list: they play right after the current song, in order."""
        self._remove_explicit_from_engine()
        added = len(items) > len(self._explicit)
        self._explicit = list(items)
        if added and not self.queue_open and self.settings.get("queue_open"):
            self.set_queue_open(True, remember=False)        # shown the way the user left it (review U-4)
        if items:
            self.engine.enqueue(self._explicit, next_up=True)
            if self.engine.state == STOPPED and self.engine.queue.current_index is None:
                self.engine.queue.jump(0)
        self._refresh_queue()

    def _enqueue(self, tracks: list[lm.Track], next_up: bool) -> None:
        ids = {t.id for t in tracks}
        rest = [e for e in self._explicit if e.track_id not in ids]
        new = [queue_item(t) for t in tracks]
        self._set_up_next(new + rest if next_up else rest + new)

    def clear_up_next(self) -> None:
        self._set_up_next([])

    def move_up_next(self, src: int, dst: int) -> None:
        """Drag-and-drop in Up next (the mock-up: take the row out, put it in at the drop row)."""
        items = list(self._explicit)
        if not (0 <= src < len(items) and 0 <= dst < len(items)) or src == dst:
            return
        it = items.pop(src)
        items.insert(dst, it)
        self._set_up_next(items)

    def _remove_up_next(self, row: int) -> None:
        if 0 <= row < len(self._explicit):
            self._set_up_next(self._explicit[:row] + self._explicit[row + 1:])

    def _play_up_next(self, row: int) -> None:
        if not 0 <= row < len(self._explicit):
            return
        item = self._explicit[row]
        rest = self._explicit[:row] + self._explicit[row + 1:]
        q = self.engine.queue
        idx = next((i for i, it in enumerate(q.items) if it is item), None)
        if idx is None:
            return
        self._explicit = [item] + rest
        self.engine.play_index(idx)
        self._prune_explicit()
        self._set_up_next(rest)
        self._after_transport_change()

    def _prune_explicit(self) -> None:
        """Drop the Up next songs that are now playing or were passed."""
        cur = self.engine.queue.current
        for i, e in enumerate(self._explicit):
            if e is cur:
                self._explicit = self._explicit[i + 1:]
                return

    def _refresh_queue(self) -> None:
        rows = []
        for e in self._explicit:
            t = self.cache.by_id.get(e.track_id)
            rows.append({"title": t.display_title if t else e.title, "artist": t.artist if t else e.artist,
                         "time": fmt_time(e.duration),
                         "art_name": (t.album if t else e.album) or e.title,
                         "art_path": self.cache.art_path(t) if t else None, "item": e})
        self.queue_panel.set_rows(rows, sum(e.duration for e in self._explicit))
        qb = self.transport.queue_btn                  # the number of added songs, also with the panel closed
        badge = f"{len(rows)}" if 0 < len(rows) < 100 else ("99+" if rows else "")
        if qb.badge != badge:
            qb.badge = badge
            qb.update()
        qb.setAccessibleName(trn("Queue · {n} song", "Queue · {n} songs", len(rows)) if rows else tr("Queue"))
        # what plays after the added songs on its own (the rest of the list), shown apart from them
        mine = {id(e) for e in self._explicit}
        q = self.engine.queue
        rest = [it for it in q.upcoming() if id(it) not in mine] if q.repeat != "one" else []
        lines = []
        for it in rest[:self.queue_panel.AFTER_ROWS]:
            t = self.cache.by_id.get(it.track_id)
            title, artist = (t.display_title, t.artist) if t else (it.title, it.artist)
            lines.append(f"{title} · {artist}" if artist else title)
        self.queue_panel.set_after(lines, len(rest), sum(it.duration for it in rest))
        if not rows:
            wraps = q.repeat == "all" and q.current is not None and len(q.items) > 1
            self.queue_panel.empty.setText(
                tr("Nothing added yet. Right-click a song and choose Play next or Add to queue.") if rest else
                tr("Nothing added yet. The list starts over when this song ends.") if wraps else
                tr("The queue is empty. Right-click a song and choose Play next or Add to queue."))

    # ---- transport ------------------------------------------------------------------------------------------------
    def toggle_play(self) -> None:
        if self._resume is not None and self.engine.state == STOPPED:
            self._start_resumed()
            return
        self._resume = None
        self.engine.toggle()
        self._update_transport()

    def next_track(self) -> None:
        self._resume = None
        self.engine.next()
        self._after_transport_change()

    def previous_track(self) -> None:
        self._resume = None
        self.engine.previous()
        self._after_transport_change()

    def set_shuffle(self, on: bool) -> None:
        self.engine.set_shuffle(bool(on))
        self.settings.set("shuffle", bool(on))
        if self._explicit:                                   # keep Up next right after the current song
            self._set_up_next(list(self._explicit))
        self._refresh_queue()                                # "Then playing" follows the new order
        self._update_transport()

    def toggle_shuffle(self) -> None:
        self.set_shuffle(not self.engine.queue.shuffle)

    def set_repeat(self, mode: str) -> None:
        self.engine.set_repeat(mode)
        self.settings.set("repeat", self.engine.queue.repeat)
        self._refresh_queue()
        self._update_transport()

    def _cycle_repeat(self) -> None:
        self.set_repeat({"off": "all", "all": "one", "one": "off"}[self.engine.queue.repeat])

    def step_volume(self, delta: float) -> None:
        self.volume_slider.setValue(int(round(min(1.0, max(0.0, self.engine.volume + delta)) * 100)))

    def seek_by(self, sec: float) -> None:
        if self.engine.state != STOPPED:
            self.engine.seek(max(0.0, self.engine.position() + sec))

    def _volume_changed(self, v: int) -> None:
        self.engine.set_volume(v / 100)
        self.settings.set("volume", v / 100)
        for sl in (self.volume_slider, self.mini.volume_slider if self.mini is not None else None):
            if sl is not None and sl.value() != v:
                sl.blockSignals(True)
                sl.setValue(v)
                sl.blockSignals(False)

    def _seek_released(self, slider=None) -> None:
        sl = slider or self.seek_slider
        if self._resume is not None and self.engine.state == STOPPED:
            item, _pos = self._resume
            self._resume = (item, sl.value() / 1000 * (item.duration or 0))
            return
        dur = self.engine.duration()
        if dur:
            self.engine.seek(sl.value() / 1000 * dur)

    # ---- output device ----------------------------------------------------------------------------------------
    def _populate_devices(self) -> None:
        self._devices = [(tr("System default"), None)]
        saved = self.settings.get("output_device")
        chosen = None
        try:
            devices = self.device_lister()
        except Exception:  # noqa: BLE001
            devices = []
        for d in devices:
            if d.hostapi == "Windows WDM-KS":
                continue          # rejects callback streams on many drivers (seen in moum deck)
            self._devices.append((d.label, d.key))
            if saved and d.key == (saved.get("name"), saved.get("hostapi", "")):
                chosen = d.key
        self.engine.device = chosen

    def device_labels(self) -> list[str]:
        return [lbl for lbl, _k in self._devices]

    def current_device_label(self) -> str:
        return next((lbl for lbl, k in self._devices if k == self.engine.device), self._devices[0][0])

    def _sync_device_label(self) -> None:
        lbl = self.current_device_label()
        short = lbl if lbl == self._devices[0][0] else lbl.split(" (")[0]
        self.transport.set_device_text(short)
        self.transport.device_btn.setToolTip(tr("Output device: {name}", name=lbl))
        self.transport.device_btn.updateGeometry()

    def _device_menu(self, anchor=None) -> None:
        m = PopupMenu("bar", self, min_width=250)
        for lbl, key in self._devices:
            add_action(m, lbl, lambda _c=False, k=key: self.set_output_device(k), checkable=True,
                       checked=key == self.engine.device)
        m.adjustSize()
        if anchor is not None:                         # Settings › Playback: below the pill
            m.popup_at(anchor.mapToGlobal(QPoint(0, anchor.height() + px(8))))
        else:
            btn = self.transport.device_btn
            g = btn.mapToGlobal(QPoint(0, 0))
            m.popup_at(QPoint(g.x(), g.y() - (m.sizeHint().height() - px(m.shadow_m) * 2) - px(8)))
        self._open_popup = m

    def set_output_device(self, key) -> None:
        key = tuple(key) if key else None
        self.settings.set("output_device", {"name": key[0], "hostapi": key[1]} if key else None)
        self.settings.save()
        self._exclusive_note = ""
        self.engine.set_device(key)
        self._sync_device_label()
        sp = self.settings_panel()
        if sp is not None and sp.section == "playback":
            sp.show_section("playback")

    # ---- show in folder ------------------------------------------------------------------------------------------
    def _focus_tracks(self) -> list[lm.Track]:
        p = self.page.page() if getattr(self, "page", None) else ""
        if p == "songs":
            return self.songs_pane.selected_tracks()
        if p == "album":
            return self.album_pane.selected_tracks() or list(self.album_pane.tmodel.tracks[:1])
        return []

    def show_in_folder(self) -> None:
        ts = self._focus_tracks()
        if ts:
            self._reveal(ts[0].path)

    def _reveal(self, path: str) -> None:
        from ...platform.reveal import reveal

        if not reveal(path):
            self.show_toast(tr("The folder could not be opened: {path}", path=path))
