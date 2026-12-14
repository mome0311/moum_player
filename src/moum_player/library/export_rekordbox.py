"""rekordbox XML ("DJ_PLAYLISTS", the format rekordbox reads in Preferences › Advanced › rekordbox xml
and File › Import). Songs stay where they are (Location = the file's own path); nothing is written into
rekordbox's own database.

  COLLECTION / TRACK      the shown metadata: Name, Artist, Album, Genre, Label, Year, TrackNumber,
                          DiscNumber, AverageBpm, Tonality ("Am"), TotalTime, DateAdded, Comments
                          (catalog number / source / purchase), Kind, Size, Rating (0-255)
     TEMPO                moum deck's beat grid (Inizio = first beat, Bpm, Metro 4/4, Battito 1)
     POSITION_MARK        hot cues 1-8 -> Num 0-7 (Type 0, colour), saved loops -> memory loops (Type 4)
  PLAYLISTS               ROOT > deck playlists (Type 1, KeyType 0 = TrackID); optional folders
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

from .export_common import (DeckExtras, ExportPlaylist, ExportTrack, clean_xml_tree, date_part, file_size, hex_rgb,
                            info_line, musical_name)

KINDS = {".mp3": "MP3 File", ".flac": "FLAC File", ".wav": "WAV File", ".aif": "AIFF File", ".aiff": "AIFF File",
         ".m4a": "M4A File", ".aac": "AAC File", ".ogg": "OGG File"}


def location(path: str) -> str:
    """file://localhost/D:/Music/a%20b.flac (forward slashes, percent-encoded)."""
    p = str(Path(path).resolve()).replace("\\", "/")
    if not p.startswith("/"):
        p = "/" + p
    return "file://localhost" + quote(p, safe="/:")


def _n(v: float) -> str:
    return f"{v:.3f}"


def _rating(stars: int) -> str:
    s = max(0, min(5, int(stars or 0)))
    return str((0, 51, 102, 153, 204, 255)[s])


def build(tracks: list[ExportTrack], playlists: list[ExportPlaylist], extras: DeckExtras | None = None,
          analysis: bool = True, version: str = "") -> ET.ElementTree:
    extras = extras or DeckExtras()
    root = ET.Element("DJ_PLAYLISTS", Version="1.0.0")
    ET.SubElement(root, "PRODUCT", Name="moum player", Version=version or "1", Company="moum")
    coll = ET.SubElement(root, "COLLECTION", Entries=str(len(tracks)))
    tid = {}
    for n, t in enumerate(tracks, start=1):
        tid[t.uid] = n
        col = extras.columns.get(t.deck_id, {}) if t.deck_id is not None else {}
        comment = " · ".join(x for x in ((col.get("comment") or "").strip(), info_line(t)) if x)
        attrs = {
            "TrackID": str(n), "Name": t.shown_title, "Artist": t.artist, "Composer": "", "Album": t.album,
            "Grouping": "", "Genre": t.genre, "Kind": KINDS.get(t.ext, (t.ext.lstrip(".").upper() + " File")),
            "Size": str(file_size(t.src)), "TotalTime": str(int(round(t.duration))),
            "DiscNumber": str(t.disc_number or 0), "TrackNumber": str(t.track_number or 0),
            "Year": str(t.year or 0), "AverageBpm": f"{t.bpm:.2f}" if t.bpm else "0.00",
            "DateAdded": date_part(t.added_at), "BitRate": str(col.get("bitrate") or 0), "SampleRate": "0",
            "Comments": comment, "PlayCount": "0", "Rating": _rating(t.rating), "Location": location(t.src),
            "Remixer": "", "Tonality": musical_name(t.key), "Label": t.label, "Mix": "",
        }
        if t.album_artist:
            attrs["AlbumArtist"] = t.album_artist
        el = ET.SubElement(coll, "TRACK", attrs)
        if not analysis or t.deck_id is None:
            continue
        g = extras.grids.get(t.deck_id)
        if g and g.get("bpm"):
            ET.SubElement(el, "TEMPO", Inizio=_n(float(g.get("first_beat_sec") or 0.0)), Bpm=f"{float(g['bpm']):.2f}",
                          Metro="4/4", Battito="1")
        for c in extras.cues.get(t.deck_id, []):
            idx = int(c.get("idx") or 0)
            r, gg, b = hex_rgb(c.get("color") or "")
            ET.SubElement(el, "POSITION_MARK", Name=c.get("name") or "", Type="0",
                          Start=_n(float(c.get("position_sec") or 0.0)),
                          Num=str(idx - 1 if 1 <= idx <= 8 else -1), Red=str(r), Green=str(gg), Blue=str(b))
        for lp in extras.loops.get(t.deck_id, []):
            ET.SubElement(el, "POSITION_MARK", Name=lp.get("name") or "", Type="4",
                          Start=_n(float(lp["start_sec"])), End=_n(float(lp["end_sec"])), Num="-1")
    pls = ET.SubElement(root, "PLAYLISTS")
    top = ET.SubElement(pls, "NODE", Type="0", Name="ROOT")
    folders: dict[str, ET.Element] = {}
    for p in playlists:
        parent = top
        if p.folder:
            parent = folders.get(p.folder)
            if parent is None:
                parent = folders[p.folder] = ET.SubElement(top, "NODE", Type="0", Name=p.folder)
        keys = [tid[u] for u in p.uids if u in tid]
        node = ET.SubElement(parent, "NODE", Name=p.name, Type="1", KeyType="0", Entries=str(len(keys)))
        for k in keys:
            ET.SubElement(node, "TRACK", Key=str(k))
    for node in [top, *folders.values()]:
        node.set("Count", str(len(list(node))))
    clean_xml_tree(root)                       # XML 1.0: control characters in a tag would make the file unreadable
    ET.indent(root, space="  ")
    return ET.ElementTree(root)


def write(path: str | Path, tracks: list[ExportTrack], playlists: list[ExportPlaylist],
          extras: DeckExtras | None = None, analysis: bool = True) -> Path:
    """Write the XML (via a .part file, so a cancelled / failed write never leaves half a file)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    build(tracks, playlists, extras, analysis).write(part, encoding="UTF-8", xml_declaration=True)
    part.replace(path)
    return path
