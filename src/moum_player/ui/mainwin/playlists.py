"""MainWindow: moum player's own playlists (review U-18 / U-3, theme 4).

They live in player.db (PlayerDB.create_playlist ... set_playlist_paths); a list holds song paths in order, a song may
be in it more than once. They show beside moum deck's playlists (read-only, marked with deck's icon). Filter of a
page of one: ("pp", id). moum deck gets them through player_changes (kind playlist) once the hand-over has a writer
for it: until then `_queue_playlist` leaves them in player.db only."""
from __future__ import annotations

import logging

from PySide6.QtCore import QPoint

from ...library import models as lm
from ...library.player_db import PlayerDBError, path_key
from ..i18n import tr, trn
from ..widgets import PopupMenu, add_action

logger = logging.getLogger(__name__)


class PlaylistMixin:
    # ==== what the player's playlists hold, as shown ========================================================
    def _rebuild_player_playlists(self) -> None:
        """self._ppl: id -> (Playlist row, [(song path, the song in the library or None)]) for plain playlists,
        in the order of the sidebar. Songs that are not in the library any more stay in the list (they come back
        with the file) but are not shown."""
        by_key = {path_key(t.path): t for t in self.cache.tracks}
        out = {}
        try:
            rows = [p for p in self.pdb.playlists() if p.kind == "list" and p.parent_id is None]
            for p in sorted(rows, key=lambda p: (p.position, p.id)):
                out[p.id] = (p, [(x, by_key.get(path_key(x))) for x in self.pdb.playlist_paths(p.id)])
        except Exception:  # noqa: BLE001 - a broken playlists table must not stop the window
            logger.warning("playlists could not be read", exc_info=True)
            out = {}
        self._ppl = out

    def player_playlists(self) -> list[tuple[int, str, list[lm.Track]]]:
        return [(pid, p.name, [t for _x, t in items if t is not None]) for pid, (p, items) in self._ppl.items()]

    def player_playlist_tracks(self, pid: int) -> list[lm.Track]:
        got = self._ppl.get(pid)
        return [t for _x, t in got[1] if t is not None] if got else []

    def player_playlist_name(self, pid: int) -> str:
        got = self._ppl.get(pid)
        return got[0].name if got else ""

    # ==== navigation ==========================================================================================
    def open_player_playlist(self, pid: int) -> None:
        if pid not in self._ppl:
            return
        self.view, self.filter = "playlists", ("pp", pid)
        self._clear_search_silently()
        self.refresh()

    # ==== make / rename / delete ==============================================================================
    def new_playlist(self, tracks: list[lm.Track] | None = None, open_it: bool = True) -> None:
        """Ctrl N, the sidebar's and the page's New playlist, and "Add to playlist > New playlist…" (with songs)."""
        if self.overlay is not None:
            return
        why = self._read_only_reason()
        if why or not self.pdb.writable:
            self.show_toast(why or tr("The moum player library cannot be changed right now."), 6000, dot="WARN")
            return
        from ..bg_job import open_panel
        from ..playlist_panel import PlaylistNamePanel

        songs = list(tracks or [])
        sub = trn("{n:,} song will be added", "{n:,} songs will be added", len(songs)) if songs else ""
        panel = PlaylistNamePanel(tr("New playlist"), sub, ok_text=tr("Create"))
        panel.named.connect(lambda name: self._create_playlist(name, songs, open_it))
        if open_panel(self, panel, tr("New playlist")) is not None:
            panel.focus_name()

    def _create_playlist(self, name: str, songs: list[lm.Track], open_it: bool) -> None:
        try:
            pid = self.pdb.create_playlist(name)
            if songs:
                self.pdb.set_playlist_paths(pid, [t.path for t in songs])
        except PlayerDBError as exc:
            self.close_overlay()
            self.show_toast(tr("The playlist could not be saved: {detail}", detail=str(exc)), 6000, dot="WARN")
            return
        self.close_overlay()
        self._queue_playlist(pid)
        self._playlists_changed()
        if open_it:
            self.open_player_playlist(pid)
        n = len(songs)
        self.show_toast(trn("Made “{name}” with {n} song.", "Made “{name}” with {n} songs.", n, name=name)
                        if n else tr("Made “{name}”.", name=name), 5000, dot="ACC")

    def rename_player_playlist(self, pid: int) -> None:
        if self.overlay is not None or pid not in self._ppl:
            return
        why = self._read_only_reason()
        if why or not self.pdb.writable:
            self.show_toast(why or tr("The moum player library cannot be changed right now."), 6000, dot="WARN")
            return
        from ..bg_job import open_panel
        from ..playlist_panel import PlaylistNamePanel

        old = self.player_playlist_name(pid)
        panel = PlaylistNamePanel(tr("Rename playlist"), old, old, ok_text=tr("Rename"))
        panel.named.connect(lambda name: self._rename_playlist(pid, name))
        if open_panel(self, panel, tr("Rename playlist")) is not None:
            panel.focus_name()

    def _rename_playlist(self, pid: int, name: str) -> None:
        try:
            self.pdb.rename_playlist(pid, name)
        except PlayerDBError as exc:
            self.close_overlay()
            self.show_toast(tr("The playlist could not be saved: {detail}", detail=str(exc)), 6000, dot="WARN")
            return
        self.close_overlay()
        self._queue_playlist(pid)
        self._playlists_changed()

    def delete_player_playlist(self, pid: int) -> None:
        """Delete (the songs stay in the library); the toast's Undo makes the playlist again from what it held."""
        got = self._ppl.get(pid)
        if got is None or self.overlay is not None:
            return
        why = self._read_only_reason()
        if why or not self.pdb.writable:
            self.show_toast(why or tr("The moum player library cannot be changed right now."), 6000, dot="WARN")
            return
        name, paths = got[0].name, [x for x, _t in got[1]]
        try:
            self.pdb.delete_playlist(pid)
        except PlayerDBError as exc:
            self.show_toast(tr("The playlist could not be deleted: {detail}", detail=str(exc)), 6000, dot="WARN")
            return
        self._queue_playlist_delete(pid)
        if self.filter and self.filter[0] == "pp" and self.filter[1] == pid:
            self.view, self.filter = "playlists", None
        self._playlists_changed()
        self.show_toast(tr("Deleted “{name}”. The songs stay in the library.", name=name), 9000,
                        actions=[("Undo", lambda: self._undo_delete_playlist(name, paths), True)], dot="ACC",
                        kind="removed")

    def _undo_delete_playlist(self, name: str, paths: list[str]) -> None:
        try:
            pid = self.pdb.create_playlist(name)
            self.pdb.set_playlist_paths(pid, paths)
        except PlayerDBError:
            logger.warning("playlist not restored", exc_info=True)
            return
        self._queue_playlist(pid)
        self._playlists_changed()

    # ==== songs in a playlist =================================================================================
    def add_to_player_playlist(self, pid: int, tracks: list[lm.Track]) -> None:
        if not tracks or pid not in self._ppl:
            return
        if not self.pdb.writable:
            self.show_toast(self._read_only_reason() or tr("The moum player library cannot be changed right now."),
                            6000, dot="WARN")
            return
        name = self.player_playlist_name(pid)
        try:
            self.pdb.add_to_playlist(pid, [t.path for t in tracks])
        except PlayerDBError as exc:
            self.show_toast(tr("The playlist could not be saved: {detail}", detail=str(exc)), 6000, dot="WARN")
            return
        self._queue_playlist(pid)
        self._playlists_changed()
        n = len(tracks)
        self.show_toast(trn("Added {n} song to “{name}”.", "Added {n} songs to “{name}”.", n, name=name), 4000,
                        dot="ACC")

    def remove_from_player_playlist(self, tracks: list[lm.Track] | None = None) -> None:
        """On a playlist page: take the selected songs out of the playlist (not out of the library)."""
        f = self.filter
        if not f or f[0] != "pp" or f[1] not in self._ppl or self.overlay is not None:
            return
        tracks = list(tracks) if tracks else self._selected_tracks()
        if not tracks or not self.pdb.writable:
            return
        pid = f[1]
        items = [x for x, _t in self._ppl[pid][1]]
        before = list(items)
        for t in tracks:                                   # one place per selected song
            key = path_key(t.path)
            for i, x in enumerate(items):
                if path_key(x) == key:
                    del items[i]
                    break
        if items == before:
            return
        name = self.player_playlist_name(pid)
        try:
            self.pdb.set_playlist_paths(pid, items)
        except PlayerDBError as exc:
            self.show_toast(tr("The playlist could not be saved: {detail}", detail=str(exc)), 6000, dot="WARN")
            return
        self._queue_playlist(pid)
        self._playlists_changed()
        n = len(before) - len(items)
        self.show_toast(trn("Took {n} song out of “{name}”.", "Took {n} songs out of “{name}”.", n, name=name), 9000,
                        actions=[("Undo", lambda: self._set_playlist_paths(pid, before), True)], dot="ACC",
                        kind="removed")

    def _set_playlist_paths(self, pid: int, paths: list[str]) -> None:
        try:
            self.pdb.set_playlist_paths(pid, paths)
        except PlayerDBError:
            logger.warning("playlist not restored", exc_info=True)
            return
        self._queue_playlist(pid)
        self._playlists_changed()

    def move_in_player_playlist(self, track: lm.Track, delta: int) -> None:
        """Move one song a place up (-1) or down (+1) in the playlist shown."""
        f = self.filter
        if not f or f[0] != "pp" or f[1] not in self._ppl or not self.pdb.writable:
            return
        pid = f[1]
        items = [x for x, _t in self._ppl[pid][1]]
        key = path_key(track.path)
        shown = [i for i, (x, t) in enumerate(self._ppl[pid][1]) if t is not None and path_key(x) == key]
        if not shown:
            return
        i = shown[0]
        j = i + delta
        if not 0 <= j < len(items):
            return
        items[i], items[j] = items[j], items[i]
        self._set_playlist_paths(pid, items)

    # ==== deck ================================================================================================
    def _queue_playlist(self, pid: int) -> None:
        """Leave the playlist (name, songs in order) for moum deck: player_changes, kind playlist. It waits in player.db
        until moum deck 5's table is there; the latest state of a playlist is all that waits."""
        got = self._ppl.get(pid)
        if got is None or not self.settings.get("deck_send_playlists"):
            return
        try:
            from ...library import deck_outbox as O

            self.pdb.queue_deck_change("playlist", playlist_id=pid,
                                       value=O.playlist_value(pid, got[0].name, [x for x, _t in got[1]]))
        except PlayerDBError:
            logger.debug("deck playlist not queued", exc_info=True)
            return
        self._kick_deck_outbox()

    def _queue_playlist_delete(self, pid: int) -> None:
        """moum deck's own copy of a deleted playlist goes with it (kind playlist_delete)."""
        if not self.settings.get("deck_send_playlists"):
            return
        try:
            from ...library import deck_outbox as O

            self.pdb.queue_deck_change("playlist_delete", playlist_id=pid, value=O.playlist_delete_value(pid))
        except PlayerDBError:
            logger.debug("deck playlist delete not queued", exc_info=True)
            return
        self._kick_deck_outbox()

    def _kick_deck_outbox(self) -> None:
        ob = getattr(self, "deck_outbox", None)
        if ob is not None:
            ob.poll()

    def _resend_playlists_if_deck_changed(self, n: int) -> None:
        """A different number of songs in moum deck's library than when the playlists were last sent: send them again."""
        if n and self.settings.get("deck_playlist_sync_count") != n:
            self.settings.set("deck_playlist_sync_count", n)
            self.settings.save()
            if self._ppl:
                self.requeue_player_playlists()

    def requeue_player_playlists(self) -> None:
        """moum deck's library was read again with other songs (a rescan): a song it did not have before is skipped by
        moum deck until the playlist is sent again, so every playlist is sent again."""
        for pid in list(self._ppl):
            self._queue_playlist(pid)

    def _playlists_changed(self) -> None:
        self._refresh_sidebar()
        self.refresh()

    # ==== menus ===============================================================================================
    def _add_to_playlist_menu(self, m: PopupMenu, tracks: list[lm.Track]) -> None:
        """"Add to playlist ▸": New playlist… and the player's playlists (a submenu of the context menu)."""
        sub = PopupMenu("context", self, min_width=210)
        sub.setTitle(tr("Add to playlist"))
        add_action(sub, tr("New playlist…"), lambda: self.new_playlist(list(tracks)), enabled=self.pdb.writable)
        if self._ppl:
            sub.addSeparator()
            for pid, (p, _items) in self._ppl.items():
                add_action(sub, p.name, lambda _c=False, i=pid: self.add_to_player_playlist(i, list(tracks)),
                           enabled=self.pdb.writable)
        m.addMenu(sub)
        self._playlist_sub = sub

    def _player_playlist_menu(self, pid: int, gpos: QPoint) -> None:
        """Right-click on a playlist of the sidebar / a card of the Playlists page."""
        if pid not in self._ppl or self.overlay is not None:
            return
        ts = self.player_playlist_tracks(pid)
        m = PopupMenu("context", self, width=210, bold_first=True)
        add_action(m, tr("Play"), lambda: self._play_from(ts, 0), enabled=bool(ts))
        add_action(m, tr("Play next"), lambda: self._enqueue(ts, True), enabled=bool(ts))
        add_action(m, tr("Add to queue"), lambda: self._enqueue(ts, False), enabled=bool(ts))
        m.addSeparator()
        add_action(m, tr("Rename…"), lambda: self.rename_player_playlist(pid), enabled=self.pdb.writable)
        add_action(m, tr("Delete playlist"), lambda: self.delete_player_playlist(pid), enabled=self.pdb.writable)
        m.popup_at(gpos)
        self._open_popup = m
