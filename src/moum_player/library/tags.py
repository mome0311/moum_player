"""Tag reading for the player's own library (P2 import / Rescan), without decoding the audio.

Adapted from moum deck's library/tags.py (same author, GPL): each container's native tag object
is read - mutagen's easy=True wrappers do not cover AIFF / WAV (their ID3 frames came back empty) -
and WAV `LIST/INFO` / AIFF `NAME` / `AUTH` chunks are the last fallback. Additions for the player:
the album artist (TPE2 / aART / albumartist), the duration and size in one call, and the raw
values are kept as read: garbled text (Shift_JIS read as Latin-1) is NOT repaired here - the
import offers the fix (library/mojibake.py) and stores it as a player override, so the file and a
later Rescan never disagree with what the user saw. Qt-free.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

MAX_TAG_TEXT = 1000          # a 10,000-character title would only make every list row / sort slower


@dataclass
class FileTags:
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    genre: str = ""
    year: int | None = None
    track_number: int | None = None
    disc_number: int | None = None
    bpm: float | None = None     # the file's BPM tag (provisional in the player; deck's analysis wins)
    key: str = ""                # the file's initial key tag
    label: str = ""              # label / publisher tag
    catalog_no: str = ""         # catalog number tag
    composer: str = ""           # composer tag (U-9)
    comment: str = ""            # comment tag (U-9; iTunes' own iTunNORM / iTunSMPB comments are not one)
    duration: float = 0.0
    file_format: str = ""
    size: int = 0
    mtime: float = 0.0
    error: str = ""              # the file could not be read at all ("" = fine)
    extra: dict = field(default_factory=dict)

    def text_fields(self) -> dict[str, str]:
        return {"title": self.title, "artist": self.artist, "album": self.album,
                "album_artist": self.album_artist, "genre": self.genre}


def _text(value) -> str:
    """First string of a mutagen value (frame / list / tuple / plain text), stripped."""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return _text(value[0]) if value else ""
    text = getattr(value, "text", None)       # ID3 frames
    if text is not None:
        return _text(text)
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace").strip("\x00 \t\r\n")
    return str(value).strip("\x00 \t\r\n")


def _cap(text: str) -> str:
    return text if len(text) <= MAX_TAG_TEXT else text[:MAX_TAG_TEXT]


def int_prefix(raw) -> int | None:
    """'3/12' -> 3, '03' -> 3, (3, 12) -> 3, '' -> None."""
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else ""
    digits = ""
    for ch in str(raw).strip():
        if not ch.isdecimal() or not ch.isascii():
            break
        digits += ch
    return int(digits[:9]) if digits else None


def _year(raw: str) -> int | None:
    try:
        y = int(str(raw).strip()[:4])
    except ValueError:
        return None
    return y if 1000 <= y <= 9999 else None


def _bpm(raw) -> float | None:
    """'128', '127.98', (128,) -> 128.0; 0 / nonsense -> None (0 = "not set" in most taggers)."""
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else ""
    try:
        v = float(str(raw).strip().replace(",", "."))
    except ValueError:
        return None
    return round(v, 2) if 20.0 <= v <= 999.0 else None


def _from_id3(tags, out: FileTags) -> None:
    def get(frame: str) -> str:
        frames = tags.getall(frame)
        return _text(frames[0]) if frames else ""
    out.title, out.album, out.genre = get("TIT2"), get("TALB"), get("TCON")
    out.album_artist = get("TPE2")
    out.artist = get("TPE1") or out.album_artist
    out.year = _year(get("TDRC") or get("TDRL") or get("TDOR") or get("TYER"))
    out.track_number, out.disc_number = int_prefix(get("TRCK")), int_prefix(get("TPOS"))
    out.bpm, out.key = _bpm(get("TBPM")), get("TKEY")[:8]
    out.label = (get("TPUB") or get("TXXX:LABEL"))[:200]
    out.catalog_no = (get("TXXX:CATALOGNUMBER") or get("TXXX:CATALOG NUMBER") or get("TXXX:CATALOG #"))[:100]
    out.composer = get("TCOM")
    out.comment = _id3_comment(tags)


def _id3_comment(tags) -> str:
    """The song's comment (COMM): the one with no description first; iTunes' own iTunNORM / iTunSMPB / iTunPGAP
    ... comments hold numbers for the player, not words for the user."""
    best = ""
    for fr in tags.getall("COMM"):
        desc = str(getattr(fr, "desc", "") or "")
        if desc.startswith("iTun"):
            continue
        text = _text(fr)
        if text and not desc:
            return text
        best = best or text
    return best


def _from_mp4(tags, out: FileTags) -> None:
    def get(key: str) -> str:
        return _text(tags.get(key))

    def num(key: str) -> int | None:
        v = tags.get(key)
        return int_prefix(v[0][0] if v and isinstance(v[0], tuple) else v)
    out.title, out.album, out.genre = get("\xa9nam"), get("\xa9alb"), get("\xa9gen")
    out.album_artist = get("aART")
    out.artist = get("\xa9ART") or out.album_artist
    out.year = _year(get("\xa9day"))
    out.track_number, out.disc_number = num("trkn"), num("disk")
    out.bpm = _bpm(tags.get("tmpo"))
    out.key = get("----:com.apple.iTunes:initialkey")[:8]
    out.label = (get("----:com.apple.iTunes:LABEL") or get("----:com.apple.iTunes:publisher"))[:200]
    out.catalog_no = (get("----:com.apple.iTunes:CATALOGNUMBER") or get("----:com.apple.iTunes:CATALOG"))[:100]
    out.composer, out.comment = get("\xa9wrt"), get("\xa9cmt")


def _from_vorbis(tags, out: FileTags) -> None:
    def get(*keys: str) -> str:
        for k in keys:
            v = tags.get(k)
            if v:
                return _text(v)
        return ""
    out.title, out.album, out.genre = get("title"), get("album"), get("genre")
    out.album_artist = get("albumartist", "album artist")
    out.artist = get("artist") or out.album_artist
    out.year = _year(get("date", "year"))
    out.track_number = int_prefix(get("tracknumber", "track"))
    out.disc_number = int_prefix(get("discnumber", "disc"))
    out.bpm = _bpm(get("bpm", "tempo"))
    out.key = get("initialkey", "key")[:8]
    out.label = get("label", "organization", "publisher")[:200]
    out.catalog_no = get("catalognumber", "catalog", "catalog #")[:100]
    out.composer, out.comment = get("composer"), get("comment", "description")


def _decode_chunk_text(raw: bytes) -> str:
    raw = raw.split(b"\x00", 1)[0]
    for enc in ("utf-8", "cp1252"):
        try:
            return raw.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1").strip()


def _from_riff_chunks(f, out: FileTags) -> None:
    """WAV `LIST/INFO` (INAM, IART, IPRD, IGNR, ICRD, ITRK) and AIFF NAME / AUTH chunks (`f`: the open file)."""
    try:
        f.seek(0)
        if True:
            head = f.read(12)
            if len(head) < 12 or head[:4] not in (b"RIFF", b"FORM"):
                return
            big = head[:4] == b"FORM"
            order = "big" if big else "little"
            while True:
                hdr = f.read(8)
                if len(hdr) < 8:
                    break
                cid, size = hdr[:4], int.from_bytes(hdr[4:], order)
                pad = size & 1
                if cid == b"LIST" and not big:
                    body = f.read(size + pad)
                    if body[:4] == b"INFO":
                        pos = 4
                        while pos + 8 <= len(body):
                            sid = body[pos:pos + 4]
                            ssz = int.from_bytes(body[pos + 4:pos + 8], "little")
                            val = _decode_chunk_text(body[pos + 8:pos + 8 + ssz])
                            pos += 8 + ssz + (ssz & 1)
                            if sid == b"INAM":
                                out.title = val
                            elif sid == b"IART":
                                out.artist = val
                            elif sid == b"IPRD":
                                out.album = val
                            elif sid == b"IGNR":
                                out.genre = val
                            elif sid == b"ICRD":
                                out.year = _year(val)
                            elif sid == b"ITRK":
                                out.track_number = int_prefix(val)
                elif big and cid in (b"NAME", b"AUTH"):
                    val = _decode_chunk_text(f.read(size + pad))
                    if cid == b"NAME":
                        out.title = val
                    else:
                        out.artist = val
                else:
                    f.seek(size + pad, 1)
    except (OSError, ValueError):
        pass


def read_file_tags(path: str | Path) -> FileTags:
    """The tags, duration, size and mtime of one file. Never raises: an unreadable file comes
    back with `error` set (and the file name standing in as the title)."""
    p = Path(path)
    out = FileTags(file_format=p.suffix.lower().lstrip("."))
    # one open per file (mutagen gets the file object): opening is what costs on Windows, where the
    # virus scanner looks at every file the first time it is opened
    try:
        fh = open(p, "rb")
    except OSError as exc:
        out.error = f"cannot be read: {exc.strerror or exc}"
        return out
    with fh:
        try:
            st = os.fstat(fh.fileno())
            out.size, out.mtime = int(st.st_size), float(st.st_mtime)
        except OSError as exc:
            out.error = f"cannot be read: {exc.strerror or exc}"
            return out
        audio = _read(p, fh, out)
    if audio is None and out.duration <= 0:
        out.error = "not an audio file moum player can read"
    for k in ("title", "artist", "album", "album_artist", "genre", "composer", "comment"):
        setattr(out, k, _cap(getattr(out, k)))
    if out.track_number is not None and out.track_number > 999:
        out.track_number = None
    if out.disc_number is not None and out.disc_number > 99:
        out.disc_number = None
    return out


def _read(p: Path, fh, out: FileTags):
    import mutagen
    import mutagen.id3
    import mutagen.mp4

    audio = None
    try:
        audio = mutagen.File(fh)
    except Exception as exc:  # noqa: BLE001 - malformed tags still leave a usable file
        logger.debug("mutagen could not parse %s: %s", p.name, exc)
    info = getattr(audio, "info", None) if audio is not None else None
    if info is not None:
        try:
            out.duration = max(0.0, float(getattr(info, "length", 0.0) or 0.0))
        except (TypeError, ValueError):
            out.duration = 0.0
    tags = getattr(audio, "tags", None) if audio is not None else None
    try:
        if tags is not None:
            module = audio.__class__.__module__
            if isinstance(tags, mutagen.id3.ID3):          # MP3, AIFF, WAV (id3 chunk)
                _from_id3(tags, out)
            elif isinstance(tags, mutagen.mp4.MP4Tags):     # m4a (AAC / ALAC)
                _from_mp4(tags, out)
            elif module.startswith(("mutagen.flac", "mutagen.ogg")):
                _from_vorbis(tags, out)
    except Exception:  # noqa: BLE001 - a malformed tag must not lose the whole file
        logger.debug("tag parse failed for %s", p.name, exc_info=True)
    if out.file_format in ("wav", "aif", "aiff") and not (out.title or out.artist or out.album):
        _from_riff_chunks(fh, out)
    if out.duration <= 0 and out.file_format in ("wav", "aif", "aiff", "flac", "mp3"):
        try:                                            # libsndfile knows the length of plain PCM files
            import soundfile as sf

            fh.seek(0)
            i = sf.info(fh)
            out.duration = float(i.frames) / float(i.samplerate) if i.samplerate else 0.0
        except Exception:  # noqa: BLE001
            pass
    return audio
