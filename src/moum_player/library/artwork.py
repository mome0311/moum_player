"""Album artwork for a track: the cover embedded in the file's tags, else a cover image next to it.

Embedded pictures are read with mutagen - ID3 APIC (mp3 / aiff / wav), MP4 `covr` (m4a / alac),
FLAC / Vorbis / Opus pictures - preferring the front cover when a file has several (adapted from
moum deck's library/artwork.py, same author). Folder images: cover / folder / front / album art
(.jpg / .jpeg / .png) in the track's folder. Pure Python, no Qt; read-only - nothing is ever written
to the audio files or their folders. Decoding and scaling happen in ui/artwork_cache.py.
"""
from __future__ import annotations

import base64
from pathlib import Path

FRONT_COVER = 3  # ID3 / FLAC picture type "Cover (front)"
FOLDER_NAMES = ("cover", "folder", "front", "albumart", "album")
FOLDER_EXTS = (".jpg", ".jpeg", ".png")


def _pick(pictures: list) -> bytes | None:
    if not pictures:
        return None
    front = [p for p in pictures if getattr(p, "type", None) == FRONT_COVER]
    pic = (front or pictures)[0]
    data = getattr(pic, "data", None)
    return bytes(data) if data else None


def embedded_artwork(path: Path) -> bytes | None:
    """Raw image bytes (JPEG/PNG) of the embedded cover, or None. Never raises."""
    try:
        import mutagen

        audio = mutagen.File(path)
    except Exception:  # noqa: BLE001 - unreadable / unsupported file / no mutagen: just no artwork
        return None
    if audio is None:
        return None
    try:
        pictures = getattr(audio, "pictures", None)          # FLAC
        if pictures:
            return _pick(list(pictures))
        tags = audio.tags
        if tags is None:
            return None
        if "covr" in tags:                                   # MP4 / M4A / ALAC
            covers = tags["covr"]
            return bytes(covers[0]) if covers else None
        apics = [tags[k] for k in tags.keys() if str(k).startswith("APIC")]   # ID3 (mp3, aiff, wav)
        if apics:
            return _pick(apics)
        blocks = tags.get("metadata_block_picture") if hasattr(tags, "get") else None   # Ogg
        if blocks:
            from mutagen.flac import Picture

            pics = []
            for b in blocks:
                try:
                    pics.append(Picture(base64.b64decode(b)))
                except Exception:  # noqa: BLE001
                    continue
            return _pick(pics)
    except Exception:  # noqa: BLE001 - odd tag layouts must never break the UI
        return None
    return None


def folder_image(path: Path) -> Path | None:
    """A cover image file in the track's folder (cover.jpg, folder.png, ...), or None."""
    try:
        folder = Path(path).parent
        by_lower = {p.name.lower(): p for p in folder.iterdir() if p.is_file()}
    except OSError:
        return None
    for stem in FOLDER_NAMES:
        for ext in FOLDER_EXTS:
            hit = by_lower.get(stem + ext)
            if hit is not None:
                return hit
    return None


def find_artwork(path: str | Path) -> bytes | None:
    """Embedded cover first, then a folder image. Never raises. An image file itself (a
    replacement cover from the player's library) is read as it is."""
    p = Path(path)
    if p.suffix.lower() in FOLDER_EXTS:
        try:
            return p.read_bytes()
        except OSError:
            return None
    data = embedded_artwork(p)
    if data:
        return data
    img = folder_image(p)
    if img is not None:
        try:
            return img.read_bytes()
        except OSError:
            return None
    return None
