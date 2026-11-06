"""P2 test helpers: small tagged audio files (tmp only) and an iTunes / Music library XML."""
from __future__ import annotations

import hashlib
import plistlib
from datetime import datetime
from pathlib import Path

from synth import write_audio


def sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def make_song(path: Path, title: str = "", artist: str = "", album: str = "", track: int | None = None,
              year: int | None = None, album_artist: str = "", genre: str = "", seconds: float = 1.0,
              value: float = 0.1, latin1: bool = False) -> Path:
    """A short audio file with tags. FLAC: Vorbis comments; WAV / AIFF / MP3-less: ID3 (latin1=True writes
    the ID3 text frames with encoding 0 - Latin-1 - exactly as old taggers wrote Shift_JIS bytes)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rate = 8000
    write_audio(path, int(rate * seconds), rate, channels=1, value=value,
                subtype="PCM_16" if path.suffix.lower() != ".flac" else None)
    ext = path.suffix.lower()
    if ext == ".flac":
        from mutagen.flac import FLAC

        f = FLAC(str(path))
        for k, v in (("title", title), ("artist", artist), ("album", album), ("albumartist", album_artist),
                     ("genre", genre)):
            if v:
                f[k] = v
        if track:
            f["tracknumber"] = str(track)
        if year:
            f["date"] = str(year)
        f.save()
        return path
    from mutagen import id3

    if ext == ".wav":
        from mutagen.wave import WAVE as Kind
    else:
        from mutagen.aiff import AIFF as Kind
    f = Kind(str(path))
    if f.tags is None:
        f.add_tags()
    enc = 0 if latin1 else 3
    for frame, v in ((id3.TIT2, title), (id3.TPE1, artist), (id3.TALB, album), (id3.TPE2, album_artist),
                     (id3.TCON, genre)):
        if v:
            f.tags.add(frame(encoding=enc, text=[v]))
    if track:
        f.tags.add(id3.TRCK(encoding=enc, text=[str(track)]))
    if year:
        f.tags.add(id3.TDRC(encoding=enc, text=[str(year)]))
    f.save()
    return path


def deck_fingerprint(db) -> dict:
    """Everything of a deck database except library_sources' rows: schema, user_version, journal mode and a
    hash of every other table's content."""
    import sqlite3

    c = sqlite3.connect(db)
    try:
        out = {
            "schema": sorted(c.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall(),
                             key=lambda r: (r[0], r[1])),
            "user_version": c.execute("PRAGMA user_version").fetchone()[0],
            "journal_mode": c.execute("PRAGMA journal_mode").fetchone()[0],
        }
        for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            if name == "library_sources":
                continue
            h = hashlib.sha256()
            for row in c.execute(f"SELECT * FROM {name} ORDER BY 1"):
                h.update(repr(row).encode())
            out["table:" + name] = h.hexdigest()
        return out
    finally:
        c.close()


def deck_sources(db) -> list[tuple]:
    import sqlite3

    c = sqlite3.connect(db)
    try:
        return c.execute("SELECT kind, path FROM library_sources ORDER BY id").fetchall()
    finally:
        c.close()


def sjis_as_latin1(text: str) -> str:
    """What a Latin-1 tag reader shows for Shift_JIS bytes ("テスト" -> "\\x83e\\x83X\\x83g")."""
    return text.encode("cp932").decode("latin-1")


def make_itunes_xml(path: Path, tracks: list[dict], music_folder: Path | None = None) -> Path:
    """tracks: {"path": Path, "Name": ..., "Artist": ..., ...} -> a Library.xml like iTunes writes."""
    entries = {}
    for i, t in enumerate(tracks, 100):
        p = Path(t["path"])
        e = {"Track ID": i, "Location": p.resolve().as_uri() if not t.get("raw_location") else t["raw_location"],
             "Date Added": datetime(2020, 1, 2, 3, 4, 5)}
        for k, v in t.items():
            if k not in ("path", "raw_location"):
                e[k] = v
        entries[str(i)] = e
    data = {"Major Version": 1, "Minor Version": 1, "Application Version": "12.13", "Tracks": entries,
            "Playlists": []}
    if music_folder is not None:
        data["Music Folder"] = Path(music_folder).resolve().as_uri() + "/"
    with open(path, "wb") as f:
        plistlib.dump(data, f)
    return path
