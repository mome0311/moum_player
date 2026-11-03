"""Write tags into audio files with mutagen - ONLY when the user ticks "Also write tags to file" in
Edit properties (off by default) and confirms. AIFF and WAV get an ID3 chunk, MP3 ID3v2, FLAC / Ogg /
Opus Vorbis comments, M4A / MP4 iTunes atoms. An empty value deletes the tag. Nothing else in the
file is touched (no artwork, no other frames). Tests only ever run this on copies in a temp folder.
"""
from __future__ import annotations

from pathlib import Path

# field -> (ID3 frame, Vorbis key, MP4 atom)
_KEYS = {
    "title": ("TIT2", "title", "\xa9nam"),
    "artist": ("TPE1", "artist", "\xa9ART"),
    "album_artist": ("TPE2", "albumartist", "aART"),
    "album": ("TALB", "album", "\xa9alb"),
    "genre": ("TCON", "genre", "\xa9gen"),
    "track_no": ("TRCK", "tracknumber", "trkn"),
    "year": ("TDRC", "date", "\xa9day"),
}
SUPPORTED = (".mp3", ".aiff", ".aif", ".aifc", ".wav", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".mp4", ".alac")


class TagWriteError(Exception):
    pass


def can_write(path: str | Path) -> bool:
    return Path(path).suffix.lower() in SUPPORTED


def _text(v) -> str:
    return "" if v is None or v == 0 and not isinstance(v, str) else str(v)


def write_tags(path: str | Path, values: dict) -> None:
    """Write `values` (keys of _KEYS; str / int / None) into the file. Raises TagWriteError."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext not in SUPPORTED:
        raise TagWriteError(f"{ext or 'this'} files are not supported")
    try:
        import mutagen
    except ImportError as exc:  # pragma: no cover
        raise TagWriteError("mutagen is not installed") from exc
    vals = {k: _text(v) for k, v in values.items() if k in _KEYS}
    try:
        if ext in (".mp3", ".aiff", ".aif", ".aifc", ".wav"):
            _write_id3(p, ext, vals)
        elif ext in (".m4a", ".mp4", ".alac"):
            _write_mp4(p, vals)
        else:
            audio = mutagen.File(str(p))
            if audio is None:
                raise TagWriteError("unknown file format")
            if audio.tags is None:
                audio.add_tags()
            for k, v in vals.items():
                key = _KEYS[k][1]
                if v:
                    audio.tags[key] = [v]
                elif key in audio.tags:
                    del audio.tags[key]
            audio.save()
    except TagWriteError:
        raise
    except Exception as exc:  # noqa: BLE001 - mutagen raises many kinds
        raise TagWriteError(str(exc) or exc.__class__.__name__) from exc


def _write_id3(p: Path, ext: str, vals: dict) -> None:
    from mutagen import id3

    if ext == ".mp3":
        from mutagen.mp3 import MP3 as Kind
    elif ext == ".wav":
        from mutagen.wave import WAVE as Kind
    else:
        from mutagen.aiff import AIFF as Kind
    audio = Kind(str(p))
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    for k, v in vals.items():
        frame = _KEYS[k][0]
        tags.delall(frame)
        if v:
            tags.add(getattr(id3, frame)(encoding=3, text=[v]))
    audio.save()


def _write_mp4(p: Path, vals: dict) -> None:
    from mutagen.mp4 import MP4

    audio = MP4(str(p))
    if audio.tags is None:
        audio.add_tags()
    for k, v in vals.items():
        atom = _KEYS[k][2]
        if not v:
            audio.tags.pop(atom, None)
        elif atom == "trkn":
            try:
                audio.tags[atom] = [(int(v), 0)]
            except ValueError:
                audio.tags.pop(atom, None)
        else:
            audio.tags[atom] = [v]
    audio.save()


def read_tags(path: str | Path) -> dict:
    """The fields of _KEYS as strings (tests / diagnostics)."""
    import mutagen

    p = Path(path)
    ext = p.suffix.lower()
    out = {}
    if ext in (".mp3", ".aiff", ".aif", ".aifc", ".wav"):
        audio = mutagen.File(str(p))
        tags = audio.tags if audio is not None else None
        for k, (frame, _v, _m) in _KEYS.items():
            fr = tags.getall(frame) if tags is not None else []
            out[k] = str(fr[0].text[0]) if fr and fr[0].text else ""
    elif ext in (".m4a", ".mp4", ".alac"):
        from mutagen.mp4 import MP4

        tags = MP4(str(p)).tags or {}
        for k, (_f, _v, atom) in _KEYS.items():
            v = tags.get(atom)
            out[k] = (str(v[0][0]) if atom == "trkn" else str(v[0])) if v else ""
    else:
        audio = mutagen.File(str(p))
        tags = audio.tags if audio is not None else None
        for k, (_f, key, _m) in _KEYS.items():
            v = tags.get(key) if tags is not None else None
            out[k] = str(v[0]) if v else ""
    return out
