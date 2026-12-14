"""Artist-name variants: the same artist written in different ways across the library.

Two names are one artist when they are equal after: Unicode NFKC (full-width -> half-width), case
folding, collapsing spaces, dropping a leading "The ". A name with a "feat. / ft. / featuring" part is
NOT merged automatically - it is listed under the main artist's group as a hint the user may tick.

Nothing here reads or writes files or databases: it works on Track-like objects (artist,
album_artist) and returns groups; the UI stores the chosen spelling as moum player overrides.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

_FEAT = re.compile(r"\s*(?:[\(\[]\s*)?\b(?:feat\.?|ft\.|featuring)\s+.*$", re.IGNORECASE)
_THE = re.compile(r"^the\s+", re.IGNORECASE)


def norm_key(name: str) -> str:
    """The comparison key of an artist name ('' for an empty name)."""
    s = unicodedata.normalize("NFKC", name or "")
    s = " ".join(s.split()).casefold()
    s = _THE.sub("", s)
    return s.strip()


def split_feat(name: str) -> tuple[str, str]:
    """('Porter Robinson', 'feat. X') for 'Porter Robinson feat. X'; (name, '') without a feat. part."""
    s = unicodedata.normalize("NFKC", name or "")
    m = _FEAT.search(s)
    if not m or m.start() == 0:
        return name, ""
    return s[:m.start()].strip(), s[m.start():].strip()


@dataclass
class VariantGroup:
    key: str                                                # norm_key of the artist
    spellings: list[tuple[str, int]]                        # (name, songs), most used first
    feat: list[tuple[str, int]] = field(default_factory=list)   # "X feat. Y" names (hint, not merged by default)

    @property
    def keep(self) -> str:
        """The default spelling to keep: the most used one."""
        return self.spellings[0][0]

    @property
    def songs(self) -> int:
        return sum(n for _s, n in self.spellings)


def _rank(name: str, count: int) -> tuple:
    """Most songs first; on a tie prefer a name that is half-width (NFKC-stable), not all lower / upper
    case, and without extra spaces."""
    stable = unicodedata.normalize("NFKC", name) == name
    mixed = name != name.lower() and name != name.upper()
    tidy = " ".join(name.split()) == name
    return (-count, not stable, not mixed, not tidy, name)


def find_groups(tracks) -> list[VariantGroup]:
    """Groups of artist spellings (artist and album artist fields) that differ only in case / width /
    spacing / "The ". Only groups with something to merge are returned, biggest first."""
    counts: Counter[str] = Counter()
    for t in tracks:
        names = {t.artist or ""}
        if getattr(t, "album_artist", ""):
            names.add(t.album_artist)
        for n in names:
            if n.strip():
                counts[n] += 1
    by_key: dict[str, Counter] = {}
    feats: list[tuple[str, int]] = []
    for name, n in counts.items():
        base, feat = split_feat(name)
        if feat:
            feats.append((name, n))
            continue
        k = norm_key(name)
        if k:
            by_key.setdefault(k, Counter())[name] += n
    groups: dict[str, VariantGroup] = {}
    for k, c in by_key.items():
        sp = sorted(c.items(), key=lambda kv: _rank(*kv))
        groups[k] = VariantGroup(k, sp)
    for name, n in feats:
        base, _f = split_feat(name)
        g = groups.get(norm_key(base))
        if g is not None:
            g.feat.append((name, n))
    out = [g for g in groups.values() if len(g.spellings) > 1]
    for g in out:
        g.feat.sort(key=lambda kv: (-kv[1], kv[0]))
    out.sort(key=lambda g: (-g.songs, g.keep.casefold()))
    return out


def changes_for(tracks, renames: dict[str, str]) -> list[tuple[object, dict]]:
    """[(track, {"artist": new, "album_artist": new})] for the songs whose artist / album artist is one
    of the `renames` keys (exact spelling -> spelling to keep). Untouched fields are left out."""
    out = []
    for t in tracks:
        form = {}
        if t.artist in renames and renames[t.artist] != t.artist:
            form["artist"] = renames[t.artist]
        aa = getattr(t, "album_artist", "") or ""
        if aa and aa in renames and renames[aa] != aa:
            form["album_artist"] = renames[aa]
        if form:
            out.append((t, form))
    return out
