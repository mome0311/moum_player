"""Undo tag writes, the player's half: after a file is restored, the player's own values for that song go back too.

tag_writer.restore_batch puts the old tags back into the FILES. The values that got into player.db with the
write (the edit dialog's override, the replacement cover chosen in the player) and, for the player's own songs,
the `library` row would still show what was written, so a later "Write tags to files" would offer to write it
again. `plan_one` works out, for one restored file, what to set back:

  - an override field (title, artist, album, ...) that still equals what the batch wrote -> the old file value
    (a value equal to moum deck's is stored as "not set", see overrides.override_for);
  - the artwork override whose picture is what the batch embedded -> removed (the file's own cover shows again);
  - an own song's `library` column that still equals what was written -> the old value.

A value the user changed since is kept and reported. Pure functions: no database, no UI; moum deck's database
is never involved. The caller (MainWindow.apply_tag_undo) saves the result on the UI thread.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from . import overrides, tag_writer as tw
from .player_db import LibRow, Override

OV_FIELDS = ("title", "artist", "album_artist", "album", "genre", "year", "track_no", "label", "catalog_no",
             "disc_no", "disc_total", "composer", "comment")
_OV_ATTR = {"disc_no": "disc_number"}              # writer field -> Override attribute (the rest are the same)
# writer field -> LibRow attribute (the file's own tags kept in player.db `library`)
LIB_FIELDS = {"title": "title", "artist": "artist", "album_artist": "album_artist", "album": "album",
              "genre": "genre", "year": "year", "track_no": "track_number", "disc_no": "disc_number",
              "bpm": "bpm", "key": "musical_key", "label": "label", "catalog_no": "catalog_no",
              "composer": "composer", "comment": "comment"}
_INTS = ("year", "track_no", "disc_no")


@dataclass
class LibraryUndo:
    path: str
    reverted: list = field(default_factory=list)       # writer field names (+ "cover") set back
    kept: list = field(default_factory=list)           # changed in the player since the write: left as they are
    override: Override | None = None                   # the new overrides row to save (None = no change)
    lib_values: dict = field(default_factory=dict)     # {library column: value} for set_library_values

    @property
    def changed(self) -> bool:
        return bool(self.reverted)


def _n(k: str, v):
    return tw._norm({k: v}).get(k)


def _cover_sha(f: str) -> str:
    try:
        return hashlib.sha1(Path(f).read_bytes()).hexdigest()
    except OSError:
        return ""


def _lib_value(k: str, old):
    if k in _INTS:
        return int(old) or None
    if k == "bpm":
        return float(old) if old else None
    return old or ""


def plan_one(entry: dict, track, ov: Override | None, row: LibRow | None, art_files: dict | None = None,
             keep_cover: bool = False) -> LibraryUndo:
    """What to set back in the player for the restored file of log `entry`. `track`: the song as the player
    shows it (needed to store an override relative to deck's value), `ov` its overrides row, `row` its own
    `library` row (own songs), `keep_cover`: the file's cover could not be restored, so leave the override."""
    out = LibraryUndo(str(entry.get("path", "")))
    new, old = entry.get("new") or {}, entry.get("old") or {}
    form: dict = {}
    for k, nv in new.items():
        if k == "cover_sha" or k not in old:
            continue
        ov_state = row_state = None                    # None: the player has no such value of its own
        if track is not None and ov is not None and k in OV_FIELDS and getattr(ov, _OV_ATTR.get(k, k)) is not None:
            ov_state = _state(k, getattr(ov, _OV_ATTR.get(k, k)), nv, old[k])
        # an analysed BPM / key is the player's own measurement (it was the source of the write), not a copy of the file
        if row is not None and k in LIB_FIELDS and not (k in ("bpm", "key") and row.bpm_origin == "analysis"):
            row_state = _state(k, getattr(row, LIB_FIELDS[k]), nv, old[k])
        if ov_state == "new":
            form[k] = old[k]
        if row_state == "new":
            out.lib_values[LIB_FIELDS[k]] = _lib_value(k, old[k])
            if k == "bpm":
                out.lib_values["bpm_origin"] = "tag" if old[k] else None
        if "new" in (ov_state, row_state):
            out.reverted.append(k)
        elif "other" in (ov_state, row_state):
            out.kept.append(k)
    o = None
    if form:
        o = overrides.override_for(track, ov, form)
    cov_new = new.get("cover_sha")
    if "cover_sha" in new and ov is not None and ov.artwork_id is not None and track is not None:
        if keep_cover:
            pass
        elif cov_new and _cover_sha((art_files or {}).get(ov.artwork_id, "")) == cov_new:
            o = o or ov.copy()
            o.artwork_id = None
            out.reverted.append("cover")
        else:
            out.kept.append("cover")
    if o is not None and o != ov:
        out.override = o
    return out


def _state(k: str, cur, new, old) -> str:
    """The player's stored value `cur` against what the batch wrote (`new`) and replaced (`old`):
    "old" (already back), "new" (still what was written) or "other" (edited since)."""
    c = _n(k, cur)
    if tw._same(k, _n(k, old), c):
        return "old"
    return "new" if tw._same(k, _n(k, new), c) else "other"
