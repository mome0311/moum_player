"""Read-only parsing of an iTunes / Music "Library.xml" export. Qt-free.

Copied from moum deck's library/itunes_import.py (same author, GPL; P2 request §3-2), with two
changes: the extension filter is the player's own (the import decides what it takes, and counts
what it leaves), and the library's "Music Folder" is returned as well - registering that one
folder with moum deck (D6) is better than one source per album folder. The XML file is only read.
"""
from __future__ import annotations

import os
import plistlib
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path


class ITunesLibraryError(Exception):
    pass


@dataclass
class ITunesTrack:
    path: Path
    title: str
    artist: str
    album: str
    genre: str
    year: int | None
    duration_sec: float
    bpm: float | None
    rating: int
    date_added: str = ""        # iTunes "Date Added" (ISO, UTC)
    album_artist: str = ""
    track_number: int | None = None
    disc_number: int | None = None


@dataclass
class ITunesLibrary:
    tracks: list[ITunesTrack] = field(default_factory=list)
    music_folder: Path | None = None      # the library's "Music Folder" (iTunes Media), when given
    missing: int = 0                      # entries whose file is not there
    other: int = 0                        # entries without a local file (streams, cloud items)
    network: int = 0                      # entries on another computer (left untouched unless asked for)


def file_url_to_path(url: str) -> Path | None:
    """POSIX URIs (file:///Users/x/track.mp3) and Windows drive-letter URIs (file:///C:/Users/x/a.mp3)
    to a usable path. Neither urlparse nor url2pathname is used: both cut the name at an unescaped
    '#' / '?', which real exports contain. A network host becomes a UNC path."""
    if not isinstance(url, str) or not url.lower().startswith("file://"):
        return None
    host, _sep, path = url[len("file://"):].partition("/")
    path = "/" + path
    if host and host.lower() != "localhost":
        path = "//" + host + path
    text = urllib.parse.unquote(path)
    if os.name == "nt":
        if len(text) >= 3 and text[0] == "/" and text[2] in ":|" and text[1].isalpha():
            text = text[1] + ":" + text[3:]
        return Path(text)
    if not (host and host.lower() != "localhost") and text.startswith("//"):
        text = "/" + text.lstrip("/")
    return Path(text)


def is_network_location(url) -> bool:
    """True for a file URI that names another computer: file://host/..., file:////host/... or a path that
    decodes to \\\\host\\... . Looking at such a path (even is_file()) makes Windows connect to that computer
    and send the user's sign-in, so a shared Library.xml must not do it unasked (review S5)."""
    if not isinstance(url, str) or not url.lower().startswith("file://"):
        return False
    host, _sep, path = url[len("file://"):].partition("/")
    if host and host.lower() != "localhost":
        return True
    text = urllib.parse.unquote("/" + path).replace("\\", "/")
    return text.startswith("//")


def _text(value, default: str = "") -> str:
    return value if isinstance(value, str) else default


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value == value and abs(value) != float("inf") else None


def _iso(value) -> str:
    """plistlib gives <date> as a naive UTC datetime."""
    from datetime import datetime, timezone
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()
    return ""


def is_itunes_xml(path: str | Path) -> bool:
    """A cheap look at the head of the file: a plist with a "Tracks" key."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return False
    return b"<plist" in head and (b"<key>Major Version</key>" in head or b"<key>Tracks</key>" in head
                                  or b"<key>Application Version</key>" in head)


def parse_itunes_library(xml_path: str | Path, check_exists: bool = True,
                         include_network: bool = False) -> ITunesLibrary:
    """`include_network`: also take songs on other computers (only after the person said so; they are
    otherwise counted in `network` and their paths are not looked at)."""
    xml_path = Path(xml_path)
    if not xml_path.exists():
        raise ITunesLibraryError(f"library file not found: {xml_path}")
    try:
        with open(xml_path, "rb") as f:
            data = plistlib.load(f)
    except Exception as exc:  # noqa: BLE001 - surfaced as a single, user-facing error type
        raise ITunesLibraryError(f"could not read {xml_path.name}: {exc}") from exc
    tracks_dict = data.get("Tracks") if isinstance(data, dict) else None
    if not isinstance(tracks_dict, dict):
        raise ITunesLibraryError(f"{xml_path.name} has no track list (not an iTunes / Music library export?)")
    lib = ITunesLibrary()
    mf = data.get("Music Folder")
    if isinstance(mf, str) and (include_network or not is_network_location(mf)):
        lib.music_folder = file_url_to_path(mf)
    for entry in tracks_dict.values():
        if not isinstance(entry, dict):
            continue
        location = entry.get("Location")
        if not include_network and is_network_location(location):
            lib.network += 1
            continue
        path = file_url_to_path(location) if location else None
        if path is None:
            lib.other += 1
            continue
        if check_exists:
            try:
                if not path.is_file():
                    lib.missing += 1
                    continue
            except OSError:
                lib.missing += 1
                continue
        year = _number(entry.get("Year"))
        bpm = _number(entry.get("BPM"))
        total_ms = _number(entry.get("Total Time"))
        rating = _number(entry.get("Rating"))
        tn, dn = _number(entry.get("Track Number")), _number(entry.get("Disc Number"))
        lib.tracks.append(ITunesTrack(
            path=path,
            title=_text(entry.get("Name"), path.stem) or path.stem,
            artist=_text(entry.get("Artist")),
            album=_text(entry.get("Album")),
            genre=_text(entry.get("Genre")),
            year=int(year) if year is not None and 1000 <= year <= 9999 else None,
            duration_sec=max(0.0, total_ms) / 1000.0 if total_ms else 0.0,
            bpm=bpm if bpm is not None and 20 <= bpm <= 999 else None,   # 0 = "not set" in iTunes
            rating=min(5, max(0, int(rating / 20))) if rating else 0,  # iTunes stores 0-100
            date_added=_iso(entry.get("Date Added")),
            album_artist=_text(entry.get("Album Artist")),
            track_number=int(tn) if tn is not None and 0 < tn < 1000 else None,
            disc_number=int(dn) if dn is not None and 0 < dn < 100 else None,
        ))
    return lib
