"""What every library export needs (moum deck USB, moum deck on this PC, rekordbox XML, Traktor NML):

  * ExportTrack - one song as it is written out: the values moum player SHOWS (overrides applied;
    "Library edits" off = moum deck's / the file's own values), plus purchase details, label and
    catalog number, the replacement cover;
  * DeckExtras - moum deck's analysis of those songs (hot cues, saved loops, beat grid, waveform
    cache) and the deck columns the player does not keep (comment, bitrate, artwork flag ...),
    read from deck's database READ-ONLY (one short `mode=ro` connection, like deck_reader);
  * key helpers - deck writes Camelot ("8A"); rekordbox wants "Am", Traktor 0-23;
  * safe file / folder names for the copies.

Nothing here writes anywhere.
"""
from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .models import Playlist, Track

OWN_ID_BASE = 1 << 40            # = ui.main_window.OWN_ID_BASE: ids of the player's own songs

# ---- keys -------------------------------------------------------------------------------------------------------------
_CAMELOT = {
    (0, False): "8B", (0, True): "5A", (1, False): "3B", (1, True): "12A", (2, False): "10B", (2, True): "7A",
    (3, False): "5B", (3, True): "2A", (4, False): "12B", (4, True): "9A", (5, False): "7B", (5, True): "4A",
    (6, False): "2B", (6, True): "11A", (7, False): "9B", (7, True): "6A", (8, False): "4B", (8, True): "1A",
    (9, False): "11B", (9, True): "8A", (10, False): "6B", (10, True): "3A", (11, False): "1B", (11, True): "10A",
}
_FROM_CAMELOT = {v: k for k, v in _CAMELOT.items()}
_NOTE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
NOTE_NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]   # rekordbox's spelling


def parse_key(text: str) -> tuple[int, bool] | None:
    """(pitch class 0-11, minor) from Camelot ("8A"), Open Key ("1m" / "6d") or a note name
    ("Am", "F#m", "Bbmin", "Eb major"). None when it is not a key."""
    s = (text or "").strip()
    if not s:
        return None
    m = re.fullmatch(r"0?(\d{1,2})\s*([ABab])", s)
    if m and 1 <= int(m.group(1)) <= 12:
        return _FROM_CAMELOT.get(f"{int(m.group(1))}{m.group(2).upper()}")
    m = re.fullmatch(r"0?(\d{1,2})\s*([mdMD])", s)
    if m and 1 <= int(m.group(1)) <= 12:
        camelot = (int(m.group(1)) + 6) % 12 + 1          # Open Key 1d = C = Camelot 8B
        return _FROM_CAMELOT.get(f"{camelot}{'A' if m.group(2).lower() == 'm' else 'B'}")
    m = re.fullmatch(r"([A-Ga-g])\s*([#♯b♭]?)\s*(m|min|minor|maj|major|M)?", s)
    if m:
        pc = _NOTE[m.group(1).lower()]
        acc = m.group(2)
        pc = (pc + (1 if acc in ("#", "♯") else -1 if acc in ("b", "♭") else 0)) % 12
        q = m.group(3) or ""
        return pc, q in ("m", "min", "minor")
    return None


def camelot(text: str) -> str:
    k = parse_key(text)
    return _CAMELOT[(k[0], k[1])] if k else ""


def musical_name(text: str) -> str:
    """rekordbox's Tonality: "Am", "F#m", "Eb"."""
    k = parse_key(text)
    return (NOTE_NAMES[k[0]] + ("m" if k[1] else "")) if k else ""


def traktor_key(text: str) -> int | None:
    """Traktor's MUSICAL_KEY VALUE: 0-11 major (C..B), 12-23 minor (Cm..Bm)."""
    k = parse_key(text)
    return (k[0] + (12 if k[1] else 0)) if k else None


def hex_rgb(color: str, default=(255, 106, 26)) -> tuple[int, int, int]:
    s = (color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except (ValueError, IndexError):
        return default


# ---- names ------------------------------------------------------------------------------------------------------------
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def safe_part(text: str, fallback: str = "Unknown", limit: int = 100) -> str:
    """One folder / file name part that every file system (FAT32 / exFAT / NTFS / APFS) accepts."""
    s = _BAD.sub("_", (text or "").strip())
    s = re.sub(r"\s+", " ", s).strip().rstrip(". ")
    if not s:
        s = fallback
    if s.split(".")[0].lower() in _RESERVED:
        s = "_" + s
    return s[:limit].rstrip(". ") or fallback


# ---- XML 1.0 -----------------------------------------------------------------------------------------------------------
# XML 1.0 allows only \t \n \r, U+0020-D7FF, U+E000-FFFD and U+10000-10FFFF. Other control characters (and lone
# surrogates) in a tag - they do turn up in old / badly converted tags - make the whole file unparseable.
_XML_BAD = re.compile("[^\x09\x0a\x0d\x20-퟿-�\U00010000-\U0010ffff]")


def xml_clean(text: str) -> str:
    """`text` without the characters XML 1.0 cannot hold (dropped, not replaced)."""
    return _XML_BAD.sub("", text) if isinstance(text, str) else text


def clean_xml_tree(root) -> None:
    """Strip XML-invalid characters from every text, tail and attribute of an ElementTree element, in place.
    Call it before serialising a rekordbox / Traktor file."""
    for el in root.iter():
        el.text, el.tail = xml_clean(el.text), xml_clean(el.tail)
        for k, v in list(el.attrib.items()):
            el.attrib[k] = xml_clean(v)


# ---- the songs --------------------------------------------------------------------------------------------------------
@dataclass
class ExportTrack:
    uid: int                       # moum player's track id (deck id, or OWN_ID_BASE + n)
    src: str                       # the audio file (absolute)
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    genre: str = ""
    year: int | None = None
    track_number: int | None = None
    disc_number: int | None = None
    duration: float = 0.0
    bpm: float | None = None
    key: str = ""
    rating: int = 0
    added_at: str = ""
    file_format: str = ""
    source: str = ""
    purchase_date: str = ""
    price: float | None = None
    currency: str = ""
    label: str = ""
    catalog_no: str = ""
    art_file: str = ""             # the player's replacement cover (an image file)
    deck_id: int | None = None     # the row in moum deck's local library (None: the player's own song)

    @property
    def ext(self) -> str:
        return Path(self.src).suffix.lower()

    @property
    def shown_title(self) -> str:
        return self.title or Path(self.src).stem


def export_track(t: Track, edits: bool = True, provisional: bool = True) -> ExportTrack:
    """`edits`: write the values moum player shows (its edits); False = moum deck's / the file's own.
    `provisional`: also write the player's provisional BPM / key (file tag, own analysis)."""
    from . import overrides

    title, artist, album, genre, track_no, year = t.title, t.artist, t.album, t.genre, t.track_number, t.year
    album_artist, added = t.album_artist, t.added_at
    if not edits:
        d = overrides.deck_values(t)
        title, artist, album, genre = d["title"], d["artist"], d["album"], d["genre"]
        track_no, year = d["track_number"], d["year"]
        album_artist = t.tag_album_artist
        added = t.deck_added if t.deck_added is not None else t.added_at
    bpm = t.bpm if (t.bpm and (provisional or not t.bpm_prov)) else None
    key = t.key if (t.key and (provisional or not t.key_prov)) else ""
    return ExportTrack(
        uid=t.id, src=str(t.path), title=title or "", artist=artist or "", album=album or "",
        album_artist=album_artist or "", genre=genre or "", year=year, track_number=track_no,
        disc_number=(t.disc_number if edits else d["disc_number"]), duration=float(t.duration or 0.0), bpm=bpm, key=key or "",
        rating=int(t.rating or 0), added_at=added or "", file_format=(t.file_format or "").lower(),
        source=t.source or "", purchase_date=getattr(t, "purchase_date", "") or "",
        price=getattr(t, "price", None), currency=getattr(t, "currency", "") or "",
        label=getattr(t, "label", "") or "", catalog_no=getattr(t, "catalog_no", "") or "",
        art_file=t.art_file or "", deck_id=None if (t.own or t.id >= OWN_ID_BASE) else int(t.id))


@dataclass
class ExportPlaylist:
    name: str
    uids: list[int]
    created_at: str = ""
    folder: str = ""               # rekordbox / Traktor: shown inside this folder ("" = top level)


def playlists_for(playlists: list[Playlist], uids: set[int]) -> list[ExportPlaylist]:
    """moum deck's playlists, limited to the exported songs (deck playlists hold deck ids)."""
    out = []
    for p in playlists:
        ids = [i for i in p.track_ids if i in uids]
        if ids:
            out.append(ExportPlaylist(p.name, ids, p.created_at))
    return out


# ---- moum deck's analysis (read-only) ---------------------------------------------------------------------------------
@dataclass
class DeckExtras:
    """deck rows of the exported songs, by deck track id."""
    columns: dict[int, dict] = field(default_factory=dict)     # comment, bitrate, has_artwork, file_added_at ...
    cues: dict[int, list[dict]] = field(default_factory=dict)  # {idx, position_sec, color, name}
    loops: dict[int, list[dict]] = field(default_factory=dict)  # {start_sec, end_sec, name}
    grids: dict[int, dict] = field(default_factory=dict)       # beatgrid row (bpm, first_beat_sec, ...)
    waveforms: dict[int, dict] = field(default_factory=dict)   # waveform_cache row
    tag_schema: str = ""
    user_version: int = 0
    schema_sql: list[str] = field(default_factory=list)        # deck's own CREATE statements


def _cols(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def _rows(conn, table: str, ids: list[int], want_waveform: bool = True) -> dict[int, list[dict]]:
    cols = _cols(conn, table)
    if "track_id" not in cols:
        return {}
    out: dict[int, list[dict]] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE track_id IN ({marks})", chunk):
            d = dict(zip(cols, r))
            out.setdefault(int(d["track_id"]), []).append(d)
    return out


def read_deck_extras(deck_db: str | Path, deck_ids: list[int], waveforms: bool = True) -> DeckExtras:
    """moum deck's analysis + extra columns for these deck track ids. Read-only; a missing / busy /
    older database gives what could be read (never raises)."""
    out = DeckExtras()
    path = Path(deck_db)
    if not path.is_file():
        return out
    conn = None
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2.0)
        conn.execute("PRAGMA query_only=ON")
        out.user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        out.schema_sql = [r[0] for r in conn.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' "
            "ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END, rowid")]
        if "key" in _cols(conn, "meta"):
            r = conn.execute("SELECT value FROM meta WHERE key='tag_schema'").fetchone()
            out.tag_schema = str(r[0]) if r else ""
        ids = sorted({int(i) for i in deck_ids})
        tcols = _cols(conn, "tracks")
        extra = [c for c in ("comment", "bitrate", "has_artwork", "file_added_at", "rating", "added_at") if c in tcols]
        if ids and extra and "id" in tcols:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                marks = ",".join("?" * len(chunk))
                for r in conn.execute(f"SELECT id, {', '.join(extra)} FROM tracks WHERE id IN ({marks})", chunk):
                    out.columns[int(r[0])] = dict(zip(extra, r[1:]))
        if ids:
            out.cues = {k: sorted(v, key=lambda d: (d.get("idx") or 0)) for k, v in _rows(conn, "cue_points", ids).items()}
            out.loops = {k: sorted(v, key=lambda d: d.get("start_sec") or 0) for k, v in _rows(conn, "loops", ids).items()}
            out.grids = {k: v[0] for k, v in _rows(conn, "beatgrid", ids).items()}
            if waveforms:
                out.waveforms = {k: v[0] for k, v in _rows(conn, "waveform_cache", ids).items()}
    except sqlite3.Error:
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    return out


def fmt_price(price: float | None, currency: str = "") -> str:
    if price is None:
        return ""
    cur = (currency or "JPY").upper()
    sym = {"JPY": "¥", "USD": "$", "EUR": "€", "GBP": "£"}.get(cur)
    if cur == "JPY":
        return f"¥{price:,.0f}"
    return f"{sym}{price:,.2f}" if sym else f"{price:,.2f} {cur}"


def info_line(t: ExportTrack) -> str:
    """Label / catalog number / source / purchase, for a comment field: "Label · CAT-001 · Bandcamp ·
    2024-05-01 ¥1,500" (empty parts left out)."""
    from .purchase_sources import source_name

    bought = " ".join(x for x in (t.purchase_date, fmt_price(t.price, t.currency)) if x)
    return " · ".join(x for x in (t.label, t.catalog_no, source_name(t.source), bought) if x)


def date_part(iso: str) -> str:
    """"2021-02-15T10:00:00+00:00" -> "2021-02-15" ("" when it is not a date)."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", iso or "")
    return m.group(0) if m else ""


def file_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0
