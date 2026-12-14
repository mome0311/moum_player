"""Purchase sources (where a song was bought): the five built-in ones plus the user's own.

The list lives in player.db (table `sources`, schema version 8); every PlayerDB loads it into this
module-level registry whenever it opens or changes it, so the places that only have a song's source
KEY (the song list column, search, exports, the sidebar, spend totals) can turn it into a label
without a database handle. The song's `source` column keeps the key, so renaming a source never
touches song rows.

Labels: a built-in source is translated (tr, "Bandcamp" / "iTunes Store" / "CD" stay as they are, "Other"
is その他 in Japanese); a name the user typed is never translated. A key that is not in the table
(a song row written by another version) is shown as "Other".
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

BUILTIN_SOURCES = (("bandcamp", "Bandcamp"), ("beatport", "Beatport"), ("itunes", "iTunes Store"), ("cd", "CD"),
                   ("other", "Other"))
FALLBACK_KEY = "other"
MAX_NAME = 40

# Icons: a source's `icon` is "" (the default below), the name of one of the generic built-in icons, or
# "file:<name>" for an image the user picked (copied into <app data>/source_icons/, see source_icons.py).
ICON_KEYS = ("store", "download", "disc", "vinyl", "cassette", "gift", "cloud", "other")
DEFAULT_ICONS = {"bandcamp": "store", "beatport": "store", "itunes": "store", "cd": "disc", "other": "other"}
DEFAULT_CUSTOM_ICON = "store"
FILE_PREFIX = "file:"
FILE_NAME_RE = re.compile(r"[0-9a-f]{16}\.(png|jpg|svg|ico)")


@dataclass(frozen=True)
class Source:
    key: str
    name: str            # as stored: the English name of a built-in, the user's text for a custom one
    position: int
    builtin: bool = False
    hidden: bool = False
    icon: str = ""       # "" = the default icon, a built-in icon name, or "file:<name>"


def _defaults() -> dict[str, Source]:
    return {k: Source(k, n, i, True, False) for i, (k, n) in enumerate(BUILTIN_SOURCES)}


_sources: dict[str, Source] = _defaults()
_icon_dir: Path | None = None


def set_icon_dir(path) -> None:
    """Where the users' icon images live (the open player.db's <app data>/source_icons)."""
    global _icon_dir
    _icon_dir = Path(path) if path else None


def default_icon(key: str | None) -> str:
    """The built-in icon a source shows until the user picks another: the disc for CD, the generic one for
    Other, the store bag for the store-like built-ins and for the user's own sources."""
    return DEFAULT_ICONS.get(key or "", DEFAULT_CUSTOM_ICON)


def valid_icon_value(value: str | None) -> bool:
    if not value:
        return True
    if value.startswith(FILE_PREFIX):
        return bool(FILE_NAME_RE.fullmatch(value[len(FILE_PREFIX):]))
    return value in ICON_KEYS


def icon_file(value: str | None) -> Path | None:
    """The image file of a "file:<name>" icon value (only for a well-formed name, so a bad value can never
    point outside the icon folder); None for other values or no icon folder."""
    if not value or not value.startswith(FILE_PREFIX) or _icon_dir is None:
        return None
    name = value[len(FILE_PREFIX):]
    return _icon_dir / name if FILE_NAME_RE.fullmatch(name) else None


def source_icon(key: str | None) -> tuple[str, str | Path]:
    """What to draw for a source: ("builtin", icon name) or ("file", path of the user's image). A missing
    image file or an unknown value falls back to the default icon."""
    s = _sources.get(key) if key else None
    value = s.icon if s is not None else ""
    f = icon_file(value)
    if f is not None and f.is_file():
        return "file", f
    if value in ICON_KEYS:
        return "builtin", value
    return "builtin", default_icon(key)


def set_sources(rows) -> None:
    """Replace the registry with the rows of the `sources` table (an empty list = the built-ins)."""
    global _sources
    got = {r.key: r for r in rows}
    _sources = got or _defaults()


def all_sources() -> list[Source]:
    return sorted(_sources.values(), key=lambda s: (s.position, s.key))


def visible_sources() -> list[Source]:
    return [s for s in all_sources() if not s.hidden]


def is_known(key) -> bool:
    return key in _sources


def get(key) -> Source | None:
    return _sources.get(key)


def source_name(key: str | None) -> str:
    """The stored name (English for a built-in) - what search matches; "" for no source, "Other" for an
    unknown key."""
    if not key:
        return ""
    s = _sources.get(key)
    return s.name if s is not None else dict(BUILTIN_SOURCES)[FALLBACK_KEY]


def source_label(key: str | None) -> str:
    """What the UI shows for a source key: translated for a built-in, the user's own text otherwise."""
    if not key:
        return ""
    from ..ui.i18n import tr

    s = _sources.get(key)
    if s is None:
        return tr("Other")
    return tr(s.name) if s.builtin else s.name


def name_variants(key: str, name: str, builtin: bool) -> set[str]:
    """Casefolded names a source answers to: its stored name and, for a built-in, its Japanese name too (so a
    custom source cannot be named like a built-in in either language)."""
    out = {name.casefold()}
    if builtin:
        from ..ui.i18n_ja import JA

        out.add(JA.get(name, name).casefold())
    return out


def source_search_text(key: str | None) -> str:
    """Everything a search for this source may match: stored name, shown name, a built-in's Japanese name."""
    s = _sources.get(key) if key else None
    if s is None:
        return source_name(key)
    return "\x00".join({s.name, source_label(key), *name_variants(s.key, s.name, s.builtin)})


def error_text(exc) -> str:
    """A PlayerDBError of a source operation in the UI language (the user's own names are filled in as typed)."""
    from ..ui.i18n import tr

    code, kw = getattr(exc, "code", ""), getattr(exc, "kw", {})
    if code == "empty":
        return tr("The source needs a name.")
    if code == "too_long":
        return tr("The name is longer than {n} characters.", n=kw.get("n", MAX_NAME))
    if code == "duplicate":
        return tr("There is already a source named “{name}”.", name=kw.get("name", ""))
    if code == "builtin":
        return tr("The built-in sources cannot be renamed or deleted. Hide them instead.")
    if code == "unknown":
        return tr("That source no longer exists.")
    if code == "icon_type":
        return tr("Choose a PNG, JPEG, SVG or ICO image.")
    if code == "icon_big":
        return tr("The image is larger than {n} MB.", n=kw.get("n", 2))
    if code == "icon_bad":
        return tr("That image could not be read.")
    return tr("The changes could not be saved: {detail}", detail=str(exc))


def source_rank(key: str | None) -> int:
    s = _sources.get(key) if key else None
    return s.position if s is not None else 10_000
