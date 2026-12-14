"""Organise files to match tags: move / rename the player's OWN songs inside the library folder to
the import layout (Settings › Library › Folder layout), using the values the library shows (tags
plus moum player's edits).

Safety rules:
  * only songs moum player imported (player.db `library`) and that sit inside the library folder;
  * a file moum deck knows (its path is in deck's tracks) IS moved too when it is inside the library folder:
    `Move.deck` marks it, and the move is recorded by PlayerDB.relocate so moum deck's row follows
    (library/deck_relink.py, under deck's lock, only while moum deck is closed). Outside the folder: never;
    this module never opens deck's database (the caller passes the paths it read). With `hold_deck` (moum deck is
    open, or not known to be closed) deck's songs are skipped ("deck") instead: the caller asks for it;
  * with the "single remixes" rule on (Settings › Library), an unofficial single remix is filed under
    <original artist>/<Remix folder>/ instead (library/single_remix.py); `only_remix` plans just those songs
    ("Tidy single remixes");
  * nothing is overwritten: a taken name gets " (2)"; an identical file already at the target is
    reported and the song is left where it is;
  * the caller updates player.db with PlayerDB.relocate (one transaction) and undoes the moves
    when that fails.
"""
from __future__ import annotations

import os
import shutil
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from .artist_variants import norm_key, split_feat
from .fs_util import is_inside
from .importer import Item, _album_groups, is_remix_item, relative_target, unique_target
from .player_db import path_key
from .tags import FileTags

SKIP_DECK, SKIP_OUTSIDE, SKIP_IDENTICAL, SKIP_MISSING, SKIP_PLAYING = (
    "deck", "outside", "identical", "missing", "playing")


@dataclass
class Move:
    src: str
    dst: str
    track: object = None
    deck: bool = False                                    # a song moum deck knows: its row is re-pointed afterwards


@dataclass
class Plan:
    moves: list[Move] = field(default_factory=list)
    in_place: int = 0                                     # already where the layout puts them
    skipped: dict[str, list[str]] = field(default_factory=dict)   # reason -> paths

    @property
    def deck_moves(self) -> int:
        """Moves of songs moum deck knows (moum deck is updated automatically afterwards)."""
        return sum(1 for m in self.moves if m.deck)

    def skip(self, reason: str, path: str) -> None:
        self.skipped.setdefault(reason, []).append(path)


def _item(t) -> Item:
    tags = FileTags(title=t.title or "", artist=t.artist or "", album=t.album or "",
                    album_artist=getattr(t, "album_artist", "") or "", track_number=t.track_number,
                    disc_number=getattr(t, "disc_number", None))
    return Item(path=t.path, key=path_key(t.path), tags=tags)


def plan(tracks, root: str, layout: str, deck_paths: set[str], playing: str = "", remix_dir: str | None = None,
         only_remix: bool = False, cancel=None, hold_deck: bool = False) -> Plan:
    """What would move where. `tracks`: the player's own songs as shown (Track-like: path, title,
    artist, album, album_artist, track_number, disc_number). `deck_paths`: path keys of every file
    moum deck has (those moves are flagged `deck`, not skipped). `playing`: the song playing now (left alone - Windows keeps it open).
    `hold_deck`: moum deck is open / not known to be closed - its songs are skipped ("deck") instead of moved.
    `remix_dir`: the single-remix subfolder name (None = the rule is off); `only_remix`: plan only the
    unofficial single remixes (needs remix_dir). `cancel`: polled; a cancelled plan is returned as far as done."""
    out = Plan()
    items, ts = [], []
    tracks = list(tracks)
    counts = Counter((t.album or "").casefold() for t in tracks if t.album)    # tracks per album, all of them
    if only_remix and not remix_dir:
        return out
    for t in tracks:
        if cancel is not None and cancel():
            return out
        k = path_key(t.path)
        if only_remix:
            a = (t.album or "").casefold()
            if not is_remix_item(_item(t), {a: {"count": counts[a]}} if a else None, False):
                continue
        if not is_inside(t.path, root):
            out.skip(SKIP_OUTSIDE, t.path)
        elif hold_deck and k in deck_paths:
            out.skip(SKIP_DECK, t.path)                   # moum deck is open (or not known to be closed): not now
        elif not os.path.isfile(t.path):
            out.skip(SKIP_MISSING, t.path)
        elif playing and k == path_key(playing):
            out.skip(SKIP_PLAYING, t.path)
        else:
            items.append(_item(t))
            ts.append(t)
    groups = _album_groups(items, fixed=False)
    for album, g in groups.items():
        g["count"] = counts.get(album, g["count"])
    flags = [bool(remix_dir) and is_remix_item(it, groups, False) for it in items]     # before the names below change
    # one artist written in different ways (case, full-width, "feat. X") is still one artist: an album is
    # filed under "Various Artists" only when it really has several (artist_variants' comparison key)
    for album, g in groups.items():
        keys, names, members = set(), Counter(), []
        for it in items:
            if (it.tags.album or "").casefold() == album:
                name = it.tags.album_artist or it.tags.artist
                base = split_feat(name)[0]
                keys.add(norm_key(base))
                names[base] += 1
                members.append(it)
        if len(keys) <= 1:
            g["artists"] = keys
            folder = sorted(names.items(), key=lambda kv: (-kv[1], kv[0] != unicodedata.normalize("NFKC", kv[0]),
                                                           kv[0] == kv[0].lower(), kv[0]))[0][0] if names else ""
            for it in members:              # the album's folder: its most used spelling (this plan only)
                if folder:
                    it.tags.album_artist = folder
    taken: set[str] = set()
    for it, t, is_rmx in zip(items, ts, flags):
        if cancel is not None and cancel():
            return out
        target = os.path.join(root, relative_target(it, layout, groups, fixed=False, remix_dir=remix_dir,
                                                    is_remix=is_rmx))
        if path_key(target) == it.key:
            out.in_place += 1
            taken.add(it.key)
            continue
        dst, identical = unique_target(target, it.path, taken)
        if identical:
            out.skip(SKIP_IDENTICAL, it.path)
            continue
        if path_key(dst) == it.key:                       # "<name> (2)" turned out to be itself
            out.in_place += 1
            taken.add(it.key)
            continue
        taken.add(path_key(dst))
        out.moves.append(Move(it.path, dst, t, deck=it.key in deck_paths))
    return out


def apply(moves: list[Move], cancel=None, progress=None) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Move the files. Returns (done [(src, dst)], failed [(src, reason)]). Never overwrites.
    `cancel` is polled before each file (the rest stay where they are); `progress(i, n)` after each."""
    done, failed = [], []
    for i, m in enumerate(moves):
        if cancel is not None and cancel():
            break
        if progress is not None:
            progress(i, len(moves))
        try:
            if os.path.exists(m.dst):
                raise OSError("a file with that name is already there")
            os.makedirs(os.path.dirname(m.dst), exist_ok=True)
            shutil.move(m.src, m.dst)
            done.append((m.src, m.dst))
        except Exception as exc:                          # noqa: BLE001 - what was moved so far must be returned
            failed.append((m.src, str(exc)))
    return done, failed


def undo(done: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Move files back (newest first). Returns the pairs that could be moved back (src, dst)."""
    back = []
    for src, dst in reversed(done):
        try:
            if os.path.exists(src) or not os.path.exists(dst):
                continue
            os.makedirs(os.path.dirname(src), exist_ok=True)
            shutil.move(dst, src)
            back.append((src, dst))
        except OSError:
            continue
    return back


def remove_empty_dirs(paths: list[str], root: str) -> int:
    """Remove the folders of `paths` (and their parents) that are now empty - only below `root`,
    never `root` itself. Returns how many were removed."""
    rk = path_key(root)
    n = 0
    dirs = {os.path.dirname(p) for p in paths}
    for start in sorted(dirs, key=lambda d: -len(os.path.normpath(d).split(os.sep))):   # deepest first
        d = start
        while d and path_key(d) != rk and is_inside(d, root):
            if not os.path.isdir(d):
                d = os.path.dirname(d)
                continue
            try:
                if os.listdir(d):
                    break
                os.rmdir(d)
                n += 1
            except OSError:
                break
            d = os.path.dirname(d)
    return n
