"""When a song counts as played, and when as skipped (iTunes-like, docs/SCHEMA_V10.md, theme 2).

  * played: once per time the song is started, when it has been LISTENED TO for half its length or 4 minutes,
    whichever comes first (a song of unknown length: 30 seconds). Listened time is the time the song actually
    played: a seek forward does not add to it, pausing stops it, a seek back plays some parts twice (it counts).
  * skipped: the next song starts (or playback stops) after 2 and before 20 seconds of listening, and the song had
    not counted as played. Shorter than 2 seconds is a mis-click; longer than 20 seconds was listened to on purpose.

The counter only decides; the caller writes (PlayerDB.record_play / record_skip, deck_outbox for moum deck).
It is fed the engine's position about every tick: a step of more than MAX_STEP seconds is a seek and adds nothing.
"""
from __future__ import annotations

from dataclasses import dataclass

PLAY_FRACTION = 0.5
PLAY_MAX_SEC = 240.0
PLAY_UNKNOWN_SEC = 30.0
SKIP_MIN_SEC = 2.0
SKIP_MAX_SEC = 20.0
MAX_STEP = 1.5                 # seconds between two position reads that still count as plain playing


def play_threshold(duration: float) -> float:
    d = float(duration or 0.0)
    if d <= 0:
        return PLAY_UNKNOWN_SEC
    return min(d * PLAY_FRACTION, PLAY_MAX_SEC)


@dataclass
class _Song:
    path: str
    threshold: float
    last_pos: float | None = None
    listened: float = 0.0
    counted: bool = False


class PlayCounter:
    def __init__(self):
        self.song: _Song | None = None

    def start(self, path: str, duration: float) -> str | None:
        """A song starts (also the same song again: repeat, or started anew). Returns "skip" when the song before
        it was skipped, else None."""
        out = self.finish()
        self.song = _Song(path=path, threshold=play_threshold(duration))
        return out

    def tick(self, pos: float, playing: bool) -> bool:
        """The position now. True when the song has just counted as played (once per start)."""
        s = self.song
        if s is None:
            return False
        if playing and s.last_pos is not None:
            step = pos - s.last_pos
            if 0 < step <= MAX_STEP:
                s.listened += step
        s.last_pos = pos
        if not s.counted and s.listened >= s.threshold:
            s.counted = True
            return True
        return False

    def finish(self) -> str | None:
        """Playback of the song ended (next song, stop). "skip" or None."""
        s, self.song = self.song, None
        if s is None or s.counted:
            return None
        return "skip" if SKIP_MIN_SEC <= s.listened < SKIP_MAX_SEC else None

    def drop(self) -> None:
        """Playback stopped: the song neither counted nor skipped (a stop is not a skip)."""
        self.song = None

    @property
    def path(self) -> str | None:
        return self.song.path if self.song is not None else None
