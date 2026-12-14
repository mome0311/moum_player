"""Volume levelling: where a song's gain comes from, how it is chosen and how it is kept from clipping. No Qt.

Sources, in this order:
  1. ReplayGain tags (REPLAYGAIN_TRACK_GAIN / _PEAK, REPLAYGAIN_ALBUM_GAIN / _PEAK): ID3 TXXX (MP3, AIFF, WAV),
     MP4 freeform atoms, Vorbis comments (FLAC). iTunNORM (Sound Check) counts as a track gain of last resort
     among the tags: it is a loudness figure for a -16 LUFS target and ReplayGain 2 aims at -18 LUFS, so 2 dB are taken off.
  2. moum deck's auto gain, when the deck database has it (`deck_gain_db`, see library/deck_gain.py).
  3. No gain (0 dB).

The pre-amp is 0 dB. A positive gain never lets a known peak go over full scale (gain <= 1 / peak); when the
peak is unknown a soft limiter takes care of the loud samples (`soft_limit`).
"""
from __future__ import annotations

import logging
import math
import re
import threading
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

import numpy as np

logger = logging.getLogger(__name__)

MODES = ("off", "track", "album")
MAX_DB = 24.0                    # a gain beyond this is a broken tag, not a measurement
SOUNDCHECK_OFFSET_DB = -2.0      # iTunNORM aims at -16 LUFS, ReplayGain 2 at -18 LUFS
LIMIT_KNEE = 0.9                 # the soft limiter leaves everything below this alone


@dataclass(frozen=True)
class LevelInfo:
    """What a song says about its own loudness (all optional)."""
    track_db: float | None = None
    track_peak: float | None = None
    album_db: float | None = None
    album_peak: float | None = None
    soundcheck_db: float | None = None
    deck_db: float | None = None


@dataclass(frozen=True)
class Applied:
    """The gain chosen for one song."""
    gain: float = 1.0                # linear factor actually applied (after the peak clamp)
    db: float = 0.0                  # 20 * log10(gain)
    wanted_db: float = 0.0           # what the source asked for, before the clamp
    source: str = ""                 # "" (none) | "track" | "album" | "soundcheck" | "deck"
    limited: bool = False            # the gain was lowered so the known peak does not clip
    soft_limit: bool = False         # peak unknown and gain > 1: the soft limiter is on


NO_GAIN = Applied()


# ---- parsing ---------------------------------------------------------------------------------------------
_NUM = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def parse_db(text) -> float | None:
    """"-6.54 dB" / "+3.2dB" / "-6,5" -> dB; None when it is not a usable number."""
    return _parse(text, MAX_DB)


def parse_peak(text) -> float | None:
    """"0.987654" -> a linear peak (> 0); None when absent or nonsense."""
    v = _parse(text, 1000.0)
    return v if v is not None and v > 0 else None


def _parse(text, limit: float) -> float | None:
    if isinstance(text, bytes):
        text = text.decode("utf-8", "ignore")
    if not isinstance(text, str):
        return None
    m = _NUM.search(text.replace("\x00", ""))
    if not m:
        return None
    try:
        v = float(m.group(0).replace(",", "."))
    except ValueError:
        return None
    return v if math.isfinite(v) and abs(v) <= limit else None


def soundcheck_db(text) -> float | None:
    """iTunNORM ("000002B0 000002B0 ...": ten hex numbers in 1/1000 W/kg) -> dB. The two loudest-channel values
    (the first two) give the gain; the louder of the two decides, so nothing clips."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "ignore")
    if not isinstance(text, str):
        return None
    parts = text.replace("\x00", " ").split()
    if len(parts) < 2:
        return None
    try:
        a, b = int(parts[0], 16), int(parts[1], 16)
    except ValueError:
        return None
    v = max(a, b)
    if v <= 0:
        return None
    db = -10.0 * math.log10(v / 1000.0) + SOUNDCHECK_OFFSET_DB
    return db if abs(db) <= MAX_DB else None


def _first(values):
    if values is None:
        return None
    if isinstance(values, (list, tuple)):
        values = values[0] if values else None
    if hasattr(values, "text") and isinstance(values.text, list):          # an ID3 frame
        values = values.text[0] if values.text else None
    return values


def read_tags(path: str) -> LevelInfo:
    """ReplayGain / Sound Check values of a file. Never raises: a file without them gives an empty LevelInfo."""
    try:
        import mutagen

        audio = mutagen.File(path)
    except Exception:  # noqa: BLE001 - unreadable / unsupported
        return LevelInfo()
    tags = getattr(audio, "tags", None)
    if tags is None:
        return LevelInfo()
    found: dict[str, object] = {}
    itun = None
    try:
        if hasattr(tags, "getall"):                                       # ID3
            for fr in tags.getall("TXXX"):
                found.setdefault(str(fr.desc).strip().lower(), _first(fr))
            for fr in tags.getall("COMM"):
                if str(getattr(fr, "desc", "")).lower() == "itunnorm":
                    itun = _first(fr)
        else:
            for key in list(tags.keys()):
                k = str(key)
                low = k.lower()
                if low.startswith("----:"):                              # MP4 freeform: ----:com.apple.iTunes:NAME
                    low = low.split(":", 2)[-1]
                if low == "itunnorm":
                    itun = _first(tags[key])
                else:
                    found.setdefault(low, _first(tags[key]))
    except Exception:  # noqa: BLE001
        logger.debug("level tags unreadable: %s", path, exc_info=True)
    return LevelInfo(
        track_db=parse_db(found.get("replaygain_track_gain")), track_peak=parse_peak(found.get("replaygain_track_peak")),
        album_db=parse_db(found.get("replaygain_album_gain")), album_peak=parse_peak(found.get("replaygain_album_peak")),
        soundcheck_db=soundcheck_db(itun))


# ---- choosing ----------------------------------------------------------------------------------------------
def db_to_gain(db: float) -> float:
    return 10.0 ** (db / 20.0)


def choose(info: LevelInfo | None, mode: str) -> Applied:
    """The gain for `mode` ("off" / "track" / "album"). Album mode: album gain, else the track gain.
    Track mode: track gain, else the album gain. Then iTunNORM, then moum deck's auto gain, then nothing."""
    if info is None or mode not in ("track", "album"):
        return NO_GAIN
    cands: list[tuple[str, float | None, float | None]] = []
    track = ("track", info.track_db, info.track_peak)
    album = ("album", info.album_db, info.album_peak)
    cands += [album, track] if mode == "album" else [track, album]
    cands += [("soundcheck", info.soundcheck_db, None), ("deck", info.deck_db, None)]
    for source, db, peak in cands:
        if db is not None:
            return _limit(source, db, peak)
    return NO_GAIN


def _limit(source: str, db: float, peak: float | None) -> Applied:
    gain = db_to_gain(db)
    limited = soft = False
    if gain > 1.0:
        if peak:
            ceiling = 1.0 / peak                      # peak * gain <= 1.0
            if gain > ceiling:
                gain, limited = max(1.0, ceiling), True
        else:
            soft = True
    real_db = 20.0 * math.log10(gain) if gain > 0 else -120.0
    return Applied(gain, real_db, db, source, limited, soft)


def soft_limit(x: np.ndarray) -> np.ndarray:
    """Smooth saturation above LIMIT_KNEE; the part below is untouched. In place, returns x."""
    a = np.abs(x)
    over = a > LIMIT_KNEE
    if over.any():
        room = 1.0 - LIMIT_KNEE
        x[over] = np.sign(x[over]) * (LIMIT_KNEE + room * np.tanh((a[over] - LIMIT_KNEE) / room))
    return x


# ---- the resolver: read once per song, off the UI thread, cached ----------------------------------------------
class LevelResolver:
    """`lookup(path)` never blocks (None until read); `request(path)` queues the read on a worker thread;
    `get(path, timeout)` waits a moment for it. `deck_db(path)` (optional) -> moum deck's gain in dB for a song."""

    def __init__(self, deck_db: Callable[[str], float | None] | None = None, cache_size: int = 4096,
                 reader: Callable[[str], LevelInfo] = read_tags):
        self.deck_db = deck_db
        self._reader = reader
        self._cache: OrderedDict[str, LevelInfo] = OrderedDict()
        self._pending: dict[str, Future] = {}
        self._lock = threading.Lock()
        self._max = cache_size
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="moum-level")

    def _load(self, path: str) -> LevelInfo:
        info = self._reader(path)
        if self.deck_db is not None:
            try:
                d = self.deck_db(path)
            except Exception:  # noqa: BLE001 - the deck DB is optional
                d = None
            if d is not None:
                info = LevelInfo(info.track_db, info.track_peak, info.album_db, info.album_peak,
                                 info.soundcheck_db, d)
        with self._lock:
            self._cache[path] = info
            self._cache.move_to_end(path)
            while len(self._cache) > self._max:
                self._cache.popitem(last=False)
            self._pending.pop(path, None)
        return info

    def lookup(self, path: str) -> LevelInfo | None:
        with self._lock:
            return self._cache.get(path)

    def request(self, path: str) -> Future:
        with self._lock:
            if path in self._cache:
                f: Future = Future()
                f.set_result(self._cache[path])
                return f
            f = self._pending.get(path)
            if f is None:
                f = self._pending[path] = self._pool.submit(self._load, path)
            return f

    def get(self, path: str, timeout: float = 0.25) -> LevelInfo | None:
        try:
            return self.request(path).result(timeout)
        except Exception:  # noqa: BLE001 - timeout or a failed read
            return self.lookup(path)

    def invalidate(self, path: str | None = None) -> None:
        with self._lock:
            if path is None:
                self._cache.clear()
            else:
                self._cache.pop(path, None)

    def close(self) -> None:
        """Drop queued reads and wait for the one in progress (a tag read plus, maybe, one short read-only query of
        moum deck's database): returning while it still holds the deck DB open left that file locked after the
        window closed (Windows then refuses to delete or replace it)."""
        self._pool.shutdown(wait=True, cancel_futures=True)
