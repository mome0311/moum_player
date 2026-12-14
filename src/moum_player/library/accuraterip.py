"""AccurateRip: check a ripped track against the checksums other people got from the same pressing. No Qt.

* disc_ids(toc) - the AccurateRip disc ID (id1, id2), the FreeDB / CDDB id and the number of audio tracks, from the
  table of contents. The ids are computed over the audio tracks only; on an enhanced CD the audio session ends
  where the data session begins minus the 11400-sector gap (cdrom.make_toc already ends the last audio track there).
* db_url(ids) / parse_db(bytes) - the database file of the disc (public, one small file per disc, asked for over
  https through online_lookup.Fetcher: generic User-Agent) and its entries: each one a header (track count, the three
  ids) followed by (confidence, crc, crc450) for every track. A 404 means "not in the database".
* checksums(frames, first, last) - the AccurateRip v1 and v2 checksums of a track's PCM (int16 stereo frames). The
  first 5 sectors minus one sample (2939 samples) of the first track and the last 5 sectors (2940 samples) of the last
  track are left out (the drives' read offsets make those unreliable); the multiplier is the 1-based sample position
  in the whole track.
* verify_track(...) - compares a track's checksums with the database entries.
* detect_offset(...) - the drive's read offset: the shift of the audio that makes a track's checksum match.
Everything is pure computation (numpy); the network goes through the fetcher given by the caller.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

import numpy as np

from .cdrom import SECTOR_FRAMES, Toc

DB_URL = "https://www.accuraterip.com/accuraterip/{a:x}/{b:x}/{c:x}/dBAR-{n:03d}-{id1:08x}-{id2:08x}-{cddb:08x}.bin"
SKIP_FIRST = 5 * SECTOR_FRAMES - 1        # samples left out at the start of the first track (2939)
SKIP_LAST = 5 * SECTOR_FRAMES             # samples left out at the end of the last track (2940)
MASK = 0xFFFFFFFF
HEADER = 13                               # tracks (1) | id1 (4) | id2 (4) | cddb (4), little endian
ENTRY_TRACK = 9                           # confidence (1) | crc (4) | crc450 (4)
DEFAULT_RANGE = 3000                      # samples: how far read offset detection looks either way
MIN_CONFIDENCE = 2                        # a checksum shared by fewer submissions is not trusted to find the offset

# per-track results
ACCURATE, NOT_IN_DB, MISMATCH, NO_OFFSET, UNVERIFIED = "accurate", "not_in_db", "mismatch", "no_offset", "unverified"


# ---- disc ids -----------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class DiscIds:
    tracks: int
    id1: int
    id2: int
    cddb: int

    @property
    def url(self) -> str:
        return db_url(self)

    def __str__(self) -> str:
        return f"{self.tracks:03d}-{self.id1:08x}-{self.id2:08x}-{self.cddb:08x}"


def _digit_sum(n: int) -> int:
    return sum(int(c) for c in str(n))


def disc_ids(toc: Toc) -> DiscIds:
    """The ids of the disc's audio session. Raises ValueError when there is no audio track."""
    audio = toc.audio_tracks
    if not audio:
        raise ValueError("no audio tracks")
    leadout = audio[-1].end                    # an enhanced CD's audio session ends before the data gap
    id1 = id2 = 0
    cddb_n = 0
    for i, t in enumerate(audio):
        id1 += t.start
        id2 += max(t.start, 1) * (i + 1)
        cddb_n += _digit_sum((t.start + 150) // 75)
    id1 += leadout
    id2 += leadout * (len(audio) + 1)
    seconds = (leadout + 150) // 75 - (audio[0].start + 150) // 75
    cddb = ((cddb_n % 255) << 24) | (seconds << 8) | len(audio)
    return DiscIds(len(audio), id1 & MASK, id2 & MASK, cddb & MASK)


def alt_disc_ids(toc: Toc) -> DiscIds | None:
    """For an enhanced CD only: the same ids but with the FreeDB id of the whole disc (data tracks and the real
    lead-out included). Which of the two the database files use is not certain, so a lookup that finds nothing tries
    this one too. None for a disc without data tracks."""
    if not toc.data_tracks or not toc.audio_tracks:
        return None
    base = disc_ids(toc)
    tracks = toc.tracks
    n = sum(_digit_sum((t.start + 150) // 75) for t in tracks)
    seconds = (toc.leadout + 150) // 75 - (tracks[0].start + 150) // 75
    cddb = ((n % 255) << 24) | (seconds << 8) | len(tracks)
    return DiscIds(base.tracks, base.id1, base.id2, cddb & MASK)


def db_url(ids: DiscIds) -> str:
    return DB_URL.format(a=ids.id1 & 0xF, b=(ids.id1 >> 4) & 0xF, c=(ids.id1 >> 8) & 0xF, n=ids.tracks, id1=ids.id1,
                         id2=ids.id2, cddb=ids.cddb)


def fetch_db(ids: DiscIds, fetcher) -> list[DbEntry]:
    """The database entries of the disc; [] = the disc is not in the database (404). OfflineError when the database
    could not be reached; ValueError for an answer that is not a dBAR file."""
    get = getattr(fetcher, "get_data", None) or fetcher.get_bytes
    try:
        data = get(db_url(ids))
    except LookupError:
        return []
    return parse_db(data, ids)


# ---- the database answer -------------------------------------------------------------------------------------------
@dataclass
class DbTrack:
    confidence: int
    crc: int
    crc450: int


@dataclass
class DbEntry:
    ids: DiscIds
    tracks: list[DbTrack] = field(default_factory=list)


def parse_db(data: bytes, ids: DiscIds | None = None) -> list[DbEntry]:
    """The entries of a dBAR file. Entries of another disc (or a cut-off tail) are left out; ValueError when the data
    is not a dBAR file at all (an error page, say)."""
    out: list[DbEntry] = []
    pos = 0
    while pos < len(data):
        if len(data) - pos < HEADER:
            break
        n, id1, id2, cddb = struct.unpack_from("<BIII", data, pos)
        size = HEADER + n * ENTRY_TRACK
        if n == 0 or pos + size > len(data):
            break
        tracks = [DbTrack(*struct.unpack_from("<BII", data, pos + HEADER + k * ENTRY_TRACK)) for k in range(n)]
        e = DbEntry(DiscIds(n, id1, id2, cddb), tracks)
        if ids is None or e.ids == ids:
            out.append(e)
        pos += size
    if not out and not (ids is not None and pos > 0):
        raise ValueError("not an AccurateRip answer")
    return out


# ---- checksums -----------------------------------------------------------------------------------------------------
def words(frames: np.ndarray) -> np.ndarray:
    """int16 stereo frames (n, 2) -> one unsigned 32-bit word per frame (left in the low half, right in the high half)."""
    arr = np.ascontiguousarray(frames, dtype="<i2").reshape(-1, 2)
    return arr.view("<u4").reshape(-1)


def _range(n: int, first: bool, last: bool) -> tuple[int, int]:
    return (SKIP_FIRST if first else 0), (n - SKIP_LAST if last else n)


def checksums(frames: np.ndarray, first: bool = False, last: bool = False) -> tuple[int, int]:
    """(v1, v2) of a track. `first` / `last`: the first / last audio track of the disc (their edges are skipped)."""
    w = words(frames)
    lo_i, hi_i = _range(len(w), first, last)
    v1 = v2 = 0
    step = 1 << 20
    for i0 in range(max(0, lo_i), max(lo_i, hi_i), step):
        i1 = min(i0 + step, hi_i)
        pos = np.arange(i0 + 1, i1 + 1, dtype=np.uint64)
        prod = w[i0:i1].astype(np.uint64) * pos
        lo = prod & np.uint64(MASK)
        hi = prod >> np.uint64(32)
        v1 += int(lo.sum())
        v2 += int(lo.sum()) + int(hi.sum())
    return v1 & MASK, v2 & MASK


# ---- comparing -----------------------------------------------------------------------------------------------------
@dataclass
class TrackVerdict:
    status: str = UNVERIFIED          # accurate | not_in_db | mismatch | no_offset | unverified
    confidence: int = 0               # accurate: the highest confidence among the matching entries
    version: int = 0                  # 1 or 2: which checksum matched


def match_track(entries: list[DbEntry], index: int, v1: int, v2: int) -> TrackVerdict | None:
    """The best match of the track (0-based `index` among the disc's audio tracks) in the entries, or None."""
    best = None
    for e in entries:
        if index >= len(e.tracks):
            continue
        t = e.tracks[index]
        if t.crc == 0 and t.confidence == 0:
            continue
        for ver, crc in ((2, v2), (1, v1)):
            if t.crc == crc and (best is None or t.confidence > best.confidence):
                best = TrackVerdict(ACCURATE, t.confidence, ver)
                break
    return best


def verify_track(entries: list[DbEntry] | None, index: int, v1: int, v2: int, offset_known: bool = True) -> TrackVerdict:
    """entries: None = the database could not be asked ("couldn't verify"); [] = the disc is not in it."""
    if entries is None:
        return TrackVerdict(UNVERIFIED)
    if not entries:
        return TrackVerdict(NOT_IN_DB)
    hit = match_track(entries, index, v1, v2)
    if hit is not None:
        return hit
    return TrackVerdict(MISMATCH if offset_known else NO_OFFSET)


# ---- the drive's read offset ----------------------------------------------------------------------------------------
def offset_windows_v1(buf: np.ndarray, base: int, n: int, lo: int, hi: int) -> dict[int, int]:
    """The v1 checksum (no edge skipping: a track in the middle of the disc) of the n-sample window that starts at
    base + offset, for every offset lo..hi, in one pass: sliding the window by one sample changes the sum by a
    constant amount (S' = S - P + n * next, P = the window's plain sum). `buf`: uint32 words; needs base + lo >= 0 and
    base + hi + n <= len(buf)."""
    win = buf[base + lo:base + lo + n].astype(np.uint64)
    s = int((win * np.arange(1, n + 1, dtype=np.uint64) & np.uint64(MASK)).sum()) & MASK
    p = int(win.sum()) & MASK
    out = {}
    for o in range(lo, hi + 1):
        out[o] = s
        if o < hi:
            first, nxt = int(buf[base + o]), int(buf[base + o + n])
            s = (s - p + n * nxt) & MASK
            p = (p - first + nxt) & MASK
    return out


def find_offsets(buf: np.ndarray, base: int, n: int, targets: dict[int, int], max_offset: int = DEFAULT_RANGE) -> list[tuple[int, int]]:
    """Offsets in -max..+max at which the track's v1 checksum is one of `targets` (checksum -> confidence), best
    confidence first. `buf`: the words of the track with at least `max_offset` extra samples before and after."""
    sums = offset_windows_v1(buf, base, n, -max_offset, max_offset)
    hits = [(o, targets[s]) for o, s in sums.items() if s in targets]
    return sorted(hits, key=lambda h: (-h[1], abs(h[0])))


FRAME450 = 450                            # the sector of a track whose checksum ("crc450") finds the offset
MAX_DETECT_TRACKS = 4


def crc450(frame_words: np.ndarray) -> int:
    """The database's "crc450" of a track: the 588 samples of the track's sector 450 (counted from the track's first
    sector), each times its 1-based place inside that sector, summed (mod 2**32)."""
    pos = np.arange(1, SECTOR_FRAMES + 1, dtype=np.uint64)
    return int((frame_words[:SECTOR_FRAMES].astype(np.uint64) * pos).sum()) & MASK


def crc450_scan(buf: np.ndarray, base: int, max_offset: int = DEFAULT_RANGE) -> np.ndarray:
    """crc450 of the sector-450 window shifted by every offset -max..+max (index = offset + max): the window starts at
    buf[base + offset]. `buf`: uint32 words with max_offset extra samples either side of the sector."""
    seg = buf[base - max_offset:base + max_offset + SECTOR_FRAMES]
    win = np.lib.stride_tricks.sliding_window_view(seg, SECTOR_FRAMES).astype(np.uint64)
    pos = np.arange(1, SECTOR_FRAMES + 1, dtype=np.uint64)
    return (win * pos).sum(axis=1) & np.uint64(MASK)


@dataclass
class OffsetResult:
    offset: int                       # samples; the drive's read offset (AccurateRip's sign)
    confidence: int                   # the highest database confidence among the matches
    tracks: list[int] = field(default_factory=list)       # the track numbers whose checksum matched there


def detect_offset(toc: Toc, entries: list[DbEntry], read_frames, max_offset: int = DEFAULT_RANGE,
                  cancelled=None) -> OffsetResult | None:
    """Find the drive's read offset with a disc that is in the database: for some tracks the sector-450 checksum
    (a few hundred samples, so reading a handful of sectors is enough) of the audio shifted by every offset in
    -max..+max is compared with the database's (entries with a confidence of at least MIN_CONFIDENCE); the offset
    at which they match - in two tracks when the disc has them - is it. `read_frames(first_sector, count)` returns
    the raw int16 frames of those sectors (no offset correction). None when nothing matches (the disc is not what the
    database knows, a damaged read) or the matches are ambiguous. Raises whatever read_frames raises."""
    audio = toc.audio_tracks
    margin = -(-max_offset // SECTOR_FRAMES) + 1                      # sectors needed either side
    cands = []                                                        # (confidence, length, index)
    for i, t in enumerate(audio):
        if t.sectors < FRAME450 + 2 * margin + 2:
            continue
        best = max((e.tracks[i].confidence for e in entries if i < len(e.tracks) and e.tracks[i].crc450), default=0)
        if best >= MIN_CONFIDENCE:
            cands.append((best, t.sectors, i))
    cands.sort(key=lambda c: (-c[0], -c[1]))
    votes: dict[int, OffsetResult] = {}
    seen = seen_hits = 0
    for conf, _len, i in cands:
        if seen >= MAX_DETECT_TRACKS or (cancelled is not None and cancelled()):
            break
        t = audio[i]
        want: dict[int, int] = {}
        for e in entries:
            if i < len(e.tracks) and e.tracks[i].crc450 and e.tracks[i].confidence >= MIN_CONFIDENCE:
                want[e.tracks[i].crc450] = max(want.get(e.tracks[i].crc450, 0), e.tracks[i].confidence)
        first = t.start + FRAME450 - margin
        buf = words(read_frames(first, 2 * margin + 1))
        vals = crc450_scan(buf, margin * SECTOR_FRAMES, max_offset)
        hits = [(int(k) - max_offset, want[int(vals[k])]) for k in np.nonzero(np.isin(vals, list(want)))[0]]
        seen += 1
        if not hits or len(hits) > 3:                                 # nothing, or silence (matches everywhere)
            continue
        seen_hits += 1
        for o, c in hits:
            r = votes.setdefault(o, OffsetResult(o, c))
            r.confidence = max(r.confidence, c)
            r.tracks.append(t.number)
        if any(len(r.tracks) >= 2 for r in votes.values()):
            break
    if not votes:
        return None
    if seen_hits >= 2 and not any(len(r.tracks) >= 2 for r in votes.values()):
        return None                                                   # tracks that disagree: no offset is trusted
    return max(votes.values(), key=lambda r: (len(r.tracks), r.confidence, -abs(r.offset)))
