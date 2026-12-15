"""MainWindow: play count, last played and skips (theme 2; the rule is in library/play_count.py).

The counts live in player.db (play_state). A play of a song moum deck has also waits in deck_outbox for deck's play
history (D-2: deck's database is never written while deck runs; whatever hands it over reads the outbox).
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from ...audio.engine import PLAYING
from ...library.play_count import PlayCounter
from ...library.player_db import PlayerDBError, path_key

logger = logging.getLogger(__name__)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PlayStatsMixin:
    _plays: PlayCounter

    def _apply_song_stats(self, tracks) -> None:
        """Put player.db's counts and dates on the shown songs (every load; a song without any gets zeros)."""
        try:
            stats = self.pdb.song_stats()
        except Exception:  # noqa: BLE001 - a damaged row must not stop the library from showing
            logger.warning("play counts could not be read", exc_info=True)
            stats = {}
        for t in tracks:
            st = stats.get(path_key(t.path)) if stats else None
            if st is None:
                if t.play_count or t.skip_count or t.last_played_at:
                    t.play_count, t.skip_count, t.last_played_at = 0, 0, ""
                continue
            t.play_count, t.skip_count, t.last_played_at = st.play_count, st.skip_count, st.last_played_at or ""

    def _count_start(self, item) -> None:
        """A song started (the engine's "track" event)."""
        prev = self._plays.path
        if self._plays.start(item.path, float(getattr(item, "duration", 0.0) or 0.0)) == "skip" and prev:
            self._note_skipped(prev)

    def _count_stop(self) -> None:
        self._plays.drop()

    def _play_clock(self) -> tuple[float, bool]:
        """(position of the playing song, playing right now)."""
        return self.engine.position(), self.engine.state == PLAYING

    def _count_tick(self) -> None:
        if self._plays.song is None:
            return
        if self._plays.tick(*self._play_clock()):
            self._note_played(self._plays.path)

    def _songs_at(self, path: str):
        k = path_key(path)
        return [t for t in self.cache.tracks if t.path == path or path_key(t.path) == k]

    def _note_played(self, path: str) -> None:
        if not self.pdb.writable:
            return                                    # read-only: nothing is kept, so the counts shown stay (PC-4)
        self.pdb.record_play(path)
        now = _now()
        songs = self._songs_at(path)
        for t in songs:
            t.play_count += 1
            t.last_played_at = now
        self.cache.stats_changed(songs)
        ob = getattr(self, "deck_outbox", None)
        if (self.settings.get("deck_send_plays") and any(not t.own for t in songs)      # moum deck has it (D-2)
                and (ob is None or ob.accepts("play"))):
            try:
                self.pdb.queue_deck_change("play", path=path, value=_utc_now())         # UTC with offset (PC-5)
            except PlayerDBError:
                logger.debug("deck play not queued", exc_info=True)
        self._repaint_song_lists()

    def _note_skipped(self, path: str) -> None:
        if not self.pdb.writable:
            return
        self.pdb.record_skip(path)
        songs = self._songs_at(path)
        for t in songs:
            t.skip_count += 1
        self.cache.stats_changed(songs)
        self._repaint_song_lists()

    def _repaint_song_lists(self) -> None:
        for v in (getattr(self, "songs_pane", None), getattr(self, "album_pane", None)):
            if v is not None:
                v.viewport().update()
