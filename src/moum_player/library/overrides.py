"""deck's values + the player's overrides (player.db) -> what the UI shows.

The deck reader builds plain Track objects from moum deck's database; this module puts the player's
own data on them in place: tag overrides (player value wins where set), the purchase source, a
replacement cover, and "removed from the library" (filtered out of the visible list). The deck's
own values are kept in `Track.deck` while a track is overridden, so an edit can be compared with
- and reverted to - what moum deck says. Nothing here reads or writes any database.
"""
from __future__ import annotations

from .models import Track
from .player_db import Override, path_key

# Track attribute <- Override field, in Track.deck order
_DECK_ATTRS = ("title", "artist", "album", "genre", "track_number", "year")
_MAP = (("title", "title"), ("artist", "artist"), ("album", "album"), ("genre", "genre"),
        ("track_number", "track_no"), ("year", "year"))


def deck_values(t: Track) -> dict:
    """moum deck's own values of the tag fields (whatever overrides are applied)."""
    vals = t.deck if t.deck is not None else tuple(getattr(t, a) for a in _DECK_ATTRS)
    return dict(zip(_DECK_ATTRS, vals))


def restore(t: Track) -> None:
    """Back to deck's values (no override)."""
    if t.deck is not None:
        for a, v in zip(_DECK_ATTRS, t.deck):
            setattr(t, a, v)
        t.deck = None
    t.source = t.art_file = ""
    t.album_artist = t.tag_album_artist


def apply_one(t: Track, o: Override | None, art_files: dict[int, str] | None = None) -> None:
    """Set `t`'s shown values from deck's + `o` (None = deck's only)."""
    restore(t)
    if o is None:
        return
    if any(getattr(o, f) is not None for _a, f in _MAP):
        t.deck = tuple(getattr(t, a) for a in _DECK_ATTRS)
        for a, f in _MAP:
            v = getattr(o, f)
            if v is None:
                continue
            if a in ("track_number", "year"):
                v = v or None                      # 0 = emptied on purpose
            setattr(t, a, v)
    t.album_artist = o.album_artist or t.tag_album_artist
    t.source = o.source or ""
    if o.artwork_id is not None and art_files:
        t.art_file = art_files.get(o.artwork_id, "")


def apply(tracks: list[Track], overrides: dict[str, Override],
          art_files: dict[int, str] | None = None) -> tuple[list[Track], list[Track]]:
    """Apply all overrides; returns (visible, removed). Paths are only normalised when there is
    something to look up (a library without player data costs nothing)."""
    if not overrides:
        for t in tracks:
            if t.deck is not None or t.source or t.album_artist != t.tag_album_artist or t.art_file:
                restore(t)
        return list(tracks), []
    visible, removed = [], []
    for t in tracks:
        o = overrides.get(path_key(t.path))
        apply_one(t, o, art_files)
        (removed if o is not None and o.removed else visible).append(t)
    return visible, removed


def override_for(t: Track, current: Override | None, form: dict) -> Override:
    """The override row after an edit: `form` holds the dialog's values for some of title / artist /
    album_artist / album / genre / track_no / year (str / int / None) and maybe source. A value
    equal to deck's is stored as "not set", so deck's later changes show through."""
    o = current.copy() if current is not None else Override(path=t.path)
    o.path = t.path
    deck = deck_values(t)
    for f, v in form.items():
        if f == "source":
            o.source = v or None
        elif f == "album_artist":
            # empty = "same as the artist" (not set); the file's own album artist is not an override either
            o.album_artist = v if v and v != t.tag_album_artist else None
        elif f in ("track_no", "year"):
            d = deck["track_number" if f == "track_no" else "year"]
            v = v or None
            o.__setattr__(f, None if v == d else (v if v is not None else 0))
        elif f in ("title", "artist", "album", "genre"):
            d = deck[f] or ""
            o.__setattr__(f, None if (v or "") == d else (v or ""))
    return o
