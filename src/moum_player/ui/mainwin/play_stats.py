"""MainWindow: play count, last played and skips (theme 2; the rule is in library/play_count.py), and the stars
(theme 3, docs/RATING.md).

The counts and the stars live in player.db (play_state). A play of a song moum deck has also waits in deck_outbox for
deck's play history (D-2), and stars given to such a song wait there for deck's own stars (D-1): deck's database is
never written while deck runs; whatever hands it over reads the outbox.

Stars of a song moum deck has: moum deck's value is the one that counts. The player keeps its own value only until
deck has taken it (then it lets go, and deck's shows); the side that changed the stars last wins. Stars of a song only
moum player has stay in player.db (and go to deck once deck has the song).
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone

from ...audio.engine import PLAYING
from ...library import deck_outbox
from ...library.play_count import PlayCounter
from ...library.player_db import PlayerDBError, path_key
from ..i18n import tr, trn

logger = logging.getLogger(__name__)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _deck_stars(t) -> int:
    """moum deck's own stars of `t` (0 for a song deck does not have)."""
    return t.deck_rating if t.deck_rating is not None else int(t.rating or 0)


def _show_stars(t, own: int | None) -> None:
    """Show the player's own stars of `t` (None: moum deck's). Works on a song already shown, too."""
    deck = _deck_stars(t)
    if own is None:
        t.rating, t.deck_rating = deck, None
    else:
        t.rating, t.deck_rating = own, deck


def _deck_song(t) -> bool:
    """moum deck has this song, by a full path the hand-over can find (a USB-style relative path cannot)."""
    return not t.own and os.path.isabs(t.path or "")


STARS = "★★★★★"


def stars_text(n: int) -> str:
    return STARS[:n] if n else tr("No stars")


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
            _show_stars(t, st.rating if st is not None else None)
            if st is None:
                if t.play_count or t.skip_count or t.last_played_at:
                    t.play_count, t.skip_count, t.last_played_at = 0, 0, ""
                continue
            t.play_count, t.skip_count, t.last_played_at = st.play_count, st.skip_count, st.last_played_at or ""
        self._queue_unsent_stars(tracks, stats)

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

    # ---- stars (theme 3) -----------------------------------------------------------------------------------------
    def set_stars(self, tracks, stars: int) -> bool:
        """Give `tracks` `stars` (0 = no stars). Saved in player.db; songs moum deck has get them in deck too
        (when moum deck is closed). False when nothing could be saved (the reason is shown)."""
        tracks = [t for t in tracks if t is not None]
        if not tracks or not 0 <= int(stars) <= 5:
            return False
        why = self._read_only_reason()
        if why:
            self.show_toast(why)
            return False
        stars = int(stars)
        try:
            self.pdb.set_ratings({t.path: stars for t in tracks})
        except PlayerDBError as exc:
            self.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            return False
        shown = []
        for t in tracks:
            shown += self._songs_at(t.path)
        shown = list({id(t): t for t in shown}.values())
        bases = {}
        for t in shown:
            bases.setdefault(path_key(t.path), _deck_stars(t))
            _show_stars(t, stars)
        self.cache.stats_changed(shown)
        if self.settings.get("deck_send_ratings"):
            for t in {path_key(t.path): t for t in tracks if _deck_song(t)}.values():
                self._queue_stars(t.path, stars, bases.get(path_key(t.path), 0))
            self.deck_outbox.poll()
        self._repaint_song_lists()
        if not self._stars_column_shown():              # no RATING column to show it: say it
            n = len({path_key(t.path) for t in tracks})
            text = (trn("{stars} for {n} song.", "{stars} for {n} songs.", n, stars=stars_text(stars)) if stars else
                    trn("Took the stars of {n} song away.", "Took the stars of {n} songs away.", n))
            self.show_toast(text, 3000, dot="ACC")
        return True

    def rate_selected(self, stars: int) -> None:
        """Alt 0-5 / Rating menu: the selected songs (nothing selected: the playing song)."""
        ts = self._selected_tracks()
        if not ts:
            cur = self.engine.queue.current
            t = self.cache.by_id.get(cur.track_id) if cur is not None else None
            ts = [t] if t is not None else []
        self.set_stars(ts, stars)

    def _stars_column_shown(self) -> bool:
        v = getattr(self, "songs_pane", None)
        return bool(v is not None and v.isVisible() and any(c[0] == "rating" for c in v.columns()))

    def _queue_stars(self, path: str, stars: int, base: int | None) -> None:
        try:
            self.pdb.queue_deck_change("rating", path=path, value=deck_outbox.rating_value(stars, base))
        except PlayerDBError:
            logger.debug("deck stars not queued", exc_info=True)

    def _queue_unsent_stars(self, tracks, stats) -> None:
        """Stars the player still holds for songs moum deck has, with nothing waiting for deck: the song came to deck
        after it got its stars (or the setting was off). They go to deck now (deck's value as read is the base)."""
        if not stats or not self.settings.get("deck_send_ratings") or not self.pdb.writable:
            return
        own = {k: st.rating for k, st in stats.items() if st.rating is not None}
        if not own:
            return
        try:
            waiting = {path_key(c.path) for c in self.pdb.deck_changes(("rating",)) if c.path}
        except Exception:  # noqa: BLE001
            return
        skip = getattr(self, "_stars_not_in_deck", set())
        for t in tracks:
            k = path_key(t.path)
            if k in own and k not in waiting and k not in skip and _deck_song(t):
                waiting.add(k)
                self._queue_stars(t.path, own[k], _deck_stars(t))

    def _ratings_released(self, released, gone: set) -> None:
        """moum deck took the player's stars (or kept its own newer ones): deck's value shows from now on."""
        deck_now = {path_key(p): d for p, _s, d in released}
        changed = []
        for t in self.cache.tracks:
            k = path_key(t.path)
            if k in gone:
                t.deck_rating = deck_now.get(k, _deck_stars(t))
                _show_stars(t, None)
                changed.append(t)
            elif k in deck_now and t.deck_rating is not None:
                t.deck_rating = deck_now[k]           # changed again meanwhile: deck's stars now are the next base (RT-1)
        if changed:
            self.cache.stats_changed(changed)
            self._repaint_song_lists()
