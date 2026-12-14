"""Traktor collection NML (NML VERSION 19): a separate .nml file - never Traktor's live collection.nml.
Import it in Traktor with the Browser's Explorer › right-click "Import Collection" (or open it as a
playlist set). Songs stay where they are.

  ENTRY            TITLE, ARTIST; LOCATION DIR "/:Music/:Artist/:" FILE VOLUME "D:"; ALBUM TITLE / TRACK;
                   INFO GENRE, LABEL, COMMENT, KEY, PLAYTIME, IMPORT_DATE yyyy/m/d, RELEASE_DATE, FILESIZE (KiB),
                   RANKING (0-255); TEMPO BPM; MUSICAL_KEY VALUE (0-11 major, 12-23 minor)
  CUE_V2           TYPE 4 = beat grid marker, TYPE 0 = hot cue (HOTCUE 0-7), TYPE 5 = loop (LEN); START/LEN in ms
  PLAYLISTS        $ROOT folder > NODE TYPE PLAYLIST > ENTRY / PRIMARYKEY TYPE TRACK KEY = VOLUME + DIR + FILE
"""
from __future__ import annotations

import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path, PureWindowsPath

from .export_common import (DeckExtras, ExportPlaylist, ExportTrack, camelot, clean_xml_tree, file_size, info_line,
                            traktor_key)


def location(path: str) -> tuple[str, str, str]:
    """(VOLUME, DIR, FILE): D:\\Music\\A\\x.flac -> ("D:", "/:Music/:A/:", "x.flac")."""
    raw = str(Path(path).resolve()) if not str(path).startswith("\\\\") else str(path)
    p = PureWindowsPath(raw) if ("\\" in raw or ":" in raw[:3]) else None
    if p is not None:
        vol = p.drive
        parts = list(p.parent.parts[1:])
        name = p.name
    else:                                                    # macOS / Linux path
        pp = Path(raw)
        vol = ""
        parts = list(pp.parent.parts[1:])
        name = pp.name
    d = "/:" + "".join(f"{x}/:" for x in parts)
    return vol, d, name


def primary_key(path: str) -> str:
    vol, d, name = location(path)
    return f"{vol}{d}{name}"


def _date(iso: str) -> str:
    try:
        y, m, d = int(iso[0:4]), int(iso[5:7]), int(iso[8:10])
        return f"{y}/{m}/{d}"
    except (ValueError, TypeError):
        return ""


def build(tracks: list[ExportTrack], playlists: list[ExportPlaylist], extras: DeckExtras | None = None,
          analysis: bool = True) -> ET.ElementTree:
    extras = extras or DeckExtras()
    today = time.strftime("%Y/%m/%d").replace("/0", "/")
    root = ET.Element("NML", VERSION="19")
    ET.SubElement(root, "HEAD", COMPANY="www.native-instruments.com", PROGRAM="Traktor")
    ET.SubElement(root, "MUSICFOLDERS")
    coll = ET.SubElement(root, "COLLECTION", ENTRIES=str(len(tracks)))
    keys: dict[int, str] = {}
    for t in tracks:
        vol, d, name = location(t.src)
        keys[t.uid] = f"{vol}{d}{name}"
        e = ET.SubElement(coll, "ENTRY", MODIFIED_DATE=today, TITLE=t.shown_title, ARTIST=t.artist)
        ET.SubElement(e, "LOCATION", DIR=d, FILE=name, VOLUME=vol, VOLUMEID=vol)
        alb = {"TITLE": t.album}
        if t.track_number:
            alb["TRACK"] = str(t.track_number)
        ET.SubElement(e, "ALBUM", alb)
        ET.SubElement(e, "MODIFICATION_INFO", AUTHOR_TYPE="user")
        col = extras.columns.get(t.deck_id, {}) if t.deck_id is not None else {}
        info = {"GENRE": t.genre, "LABEL": t.label,
                "COMMENT": " · ".join(x for x in ((col.get("comment") or "").strip(), info_line(t)) if x),
                "KEY": camelot(t.key), "PLAYTIME": str(int(round(t.duration))),
                "PLAYTIME_FLOAT": f"{t.duration:.6f}", "IMPORT_DATE": _date(t.added_at),
                "FILESIZE": str(file_size(t.src) // 1024), "RANKING": str(max(0, min(5, t.rating)) * 51)}
        if t.year:
            info["RELEASE_DATE"] = f"{t.year}/1/1"
        if t.catalog_no:
            info["CATALOG_NUMBER"] = t.catalog_no
        if col.get("bitrate"):
            info["BITRATE"] = str(int(col["bitrate"]) * (1000 if int(col["bitrate"]) < 10000 else 1))
        ET.SubElement(e, "INFO", {k: v for k, v in info.items() if v not in ("", None)})
        if t.bpm:
            ET.SubElement(e, "TEMPO", BPM=f"{t.bpm:.6f}", BPM_QUALITY="100.000000")
        tk = traktor_key(t.key)
        if tk is not None:
            ET.SubElement(e, "MUSICAL_KEY", VALUE=str(tk))
        if not analysis or t.deck_id is None:
            continue
        g = extras.grids.get(t.deck_id)
        if g and g.get("bpm"):
            ET.SubElement(e, "CUE_V2", NAME="AutoGrid", DISPL_ORDER="0", TYPE="4",
                          START=f"{float(g.get('first_beat_sec') or 0.0) * 1000:.6f}", LEN="0.000000", REPEATS="-1",
                          HOTCUE="-1")
        for c in extras.cues.get(t.deck_id, []):
            idx = int(c.get("idx") or 0)
            ET.SubElement(e, "CUE_V2", NAME=c.get("name") or "n.n.", DISPL_ORDER="0", TYPE="0",
                          START=f"{float(c.get('position_sec') or 0.0) * 1000:.6f}", LEN="0.000000", REPEATS="-1",
                          HOTCUE=str(idx - 1 if 1 <= idx <= 8 else -1))
        for lp in extras.loops.get(t.deck_id, []):
            a, b = float(lp["start_sec"]), float(lp["end_sec"])
            ET.SubElement(e, "CUE_V2", NAME=lp.get("name") or "n.n.", DISPL_ORDER="0", TYPE="5",
                          START=f"{a * 1000:.6f}", LEN=f"{(b - a) * 1000:.6f}", REPEATS="-1", HOTCUE="-1")
    ET.SubElement(root, "SETS", ENTRIES="0")
    pls = ET.SubElement(root, "PLAYLISTS")
    top = ET.SubElement(pls, "NODE", TYPE="FOLDER", NAME="$ROOT")
    subs = ET.SubElement(top, "SUBNODES")
    folders: dict[str, ET.Element] = {}
    for p in playlists:
        parent = subs
        if p.folder:
            parent = folders.get(p.folder)
            if parent is None:
                fnode = ET.SubElement(subs, "NODE", TYPE="FOLDER", NAME=p.folder)
                parent = folders[p.folder] = ET.SubElement(fnode, "SUBNODES")
        ks = [keys[u] for u in p.uids if u in keys]
        node = ET.SubElement(parent, "NODE", TYPE="PLAYLIST", NAME=p.name)
        pl = ET.SubElement(node, "PLAYLIST", ENTRIES=str(len(ks)), TYPE="LIST", UUID=uuid.uuid4().hex)
        for k in ks:
            en = ET.SubElement(pl, "ENTRY")
            ET.SubElement(en, "PRIMARYKEY", TYPE="TRACK", KEY=k)
    for s in [subs, *folders.values()]:
        s.set("COUNT", str(len(list(s))))
    clean_xml_tree(root)                       # XML 1.0: control characters in a tag would make the file unreadable
    ET.indent(root, space="  ")
    return ET.ElementTree(root)


def write(path: str | Path, tracks: list[ExportTrack], playlists: list[ExportPlaylist],
          extras: DeckExtras | None = None, analysis: bool = True) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    build(tracks, playlists, extras, analysis).write(part, encoding="UTF-8", xml_declaration=True)
    part.replace(path)
    return path
