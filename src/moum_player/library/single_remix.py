"""Unofficial single remixes (bootlegs, edits, free downloads ...) are filed in the ORIGINAL artist's folder:

    <library>/<original artist>/Remix/<file>        instead of      <library>/<artist>/<album>/<file>

`is_single_remix(values, album_count)` decides. A track is a single remix when BOTH hold:

  1. its title (or the "version" part: a bracket group, or the text after " - ") has a remix-type keyword -
     Remix, Edit, Bootleg (Mix), Flip, VIP, Rework, Refix, Mashup / Mash-up, or Japanese リミックス - matched
     case-insensitively on word boundaries. Official edits ("Radio Edit", "Single Edit" ...) do not count;
  2. it is a single, not a track of a remix album. It is a single when the album tag is empty; or equals the title
     (with " - Single" / " (Single)" stripped, or the remix part left out); or it is the only track of its album
     in the batch / library and the album is not a compilation. An album (or album artist) called "Remixes" / "Remix Album"
     is a remix album: its tracks are never moved.

The folder is the main artist of the ARTIST tag (artist_credit.main_artist: "A feat. B" -> "A"); the remixer is not
used. Nothing here touches files, tags, player.db or moum deck.
"""
from __future__ import annotations

import re
import unicodedata

from . import artist_credit

DEFAULT_DIR = "Remix"
MAX_DIR = 40

_OPEN = "（(\\[［【"
_CLOSE = ")）\\]］】"
_BRACKET = re.compile(rf"[{_OPEN}]([^{_CLOSE}]*)[{_CLOSE}]")
_DASH = re.compile(r"\s[-–—]\s")
_KEYWORD = re.compile(r"(?<![\w])(remix|edit|bootleg(?:\s+mix)?|flip|vip|rework|refix|mash-?up)(?![\w])", re.IGNORECASE)
_JA_KEYWORD = "リミックス"
# "Radio Edit", "Single Edit" ... are the label's own shortened versions, not an unofficial remix
_OFFICIAL_EDIT = {"radio", "single", "album", "clean", "short", "video", "tv", "explicit", "censored", "instrumental"}
_REMIX_ALBUM = re.compile(r"(?<![\w])(?:remixes|remixed|remix\s+album|remix\s+collection)(?![\w])|"
                          r"リミックス(?:集|アルバム|・アルバム|ズ)|ミックス集", re.IGNORECASE)
_SINGLE_TAIL = re.compile(r"\s*(?:[-–—]\s*single|[(（\[［]\s*single\s*[)）\]］])\s*$", re.IGNORECASE)

_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def _get(values, name: str):
    if isinstance(values, dict):
        return values.get(name)
    return getattr(values, name, None)


def _text(values, name: str) -> str:
    v = _get(values, name)
    return v.strip() if isinstance(v, str) else ""


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def _version_parts(title: str) -> list[str]:
    """The parts of a title that name the version: bracket contents and what follows " - "."""
    parts = [m.group(1) for m in _BRACKET.finditer(title)]
    parts += _DASH.split(title)[1:]
    return parts


def _has_keyword(part: str) -> bool:
    if _JA_KEYWORD in part:
        return True
    for m in _KEYWORD.finditer(part):
        if m.group(1).lower() == "edit":
            words = re.findall(r"[\w']+", part[:m.start()].lower())
            if words and words[-1] in _OFFICIAL_EDIT:
                continue
        return True
    return False


def has_remix_keyword(title: str) -> bool:
    return any(_has_keyword(p) for p in _version_parts(title or ""))


def _without_remix(title: str) -> str:
    """The title with its remix bracket groups / " - ..." tail left out ("Song (X Remix)" -> "Song")."""
    def drop(m: re.Match) -> str:
        return "" if _has_keyword(m.group(1)) else m.group(0)

    s = _BRACKET.sub(drop, title)
    head, *tail = _DASH.split(s)
    kept = [t for t in tail if not _has_keyword(t)]
    return " - ".join([head, *kept]).strip()


def _strip_single(album: str) -> str:
    return _SINGLE_TAIL.sub("", album).strip()


def is_remix_album(album: str, album_artist: str = "") -> bool:
    return bool(_REMIX_ALBUM.search(album or "") or _REMIX_ALBUM.search(album_artist or ""))


def is_single(values, album_count: int | None = None) -> bool:
    """Is the track a single (not a track of an album)? `album_count`: how many tracks of its album are in the
    batch / library (None = not known: that rule is not used)."""
    album, title = _text(values, "album"), _text(values, "title")
    if not album:
        return True
    base = _norm(_strip_single(album))
    t = _norm(title)
    plain = _norm(_without_remix(title))
    if base and base in (t, plain):
        return True
    if base and _norm(_without_remix(_strip_single(album))) in (t, plain):
        return True
    return bool(album_count is not None and album_count <= 1 and not _get(values, "compilation"))


def is_single_remix(values, album_count: int | None = None) -> bool:
    """values: dict or object with title, artist, album, album_artist, compilation (all optional)."""
    title = _text(values, "title")
    if not title or not has_remix_keyword(title):
        return False
    if is_remix_album(_text(values, "album"), _text(values, "album_artist")):
        return False
    if not original_artist(values):
        return False                                   # no artist tag: nowhere to file it
    return is_single(values, album_count)


def original_artist(values) -> str:
    """The folder's artist: the main artist of the ARTIST tag ("" when it has none)."""
    artist = _text(values, "artist")
    if not artist:
        return ""
    return artist_credit.main_artist(artist, feat_only=True).strip()


# ---- the subfolder's name (Settings › Library) ---------------------------------------------------------------
def valid_dir_name(name) -> str:
    """The name as a folder name, or "" when it is not usable (empty, a path, a Windows-forbidden character,
    a device name, "." / "..", a trailing dot, longer than MAX_DIR)."""
    if not isinstance(name, str):
        return ""
    s = name.strip()
    if not s or len(s) > MAX_DIR or _BAD_CHARS.search(s) or s in (".", "..") or s != s.rstrip(". "):
        return ""
    if s.split(".")[0].lower() in _RESERVED:
        return ""
    return s


def dir_name(settings) -> str:
    """The subfolder's name from Settings (a usable one, else "Remix"), whether the rule is on or not."""
    return valid_dir_name(settings.get("remix_folder_name")) or DEFAULT_DIR


def remix_dir(settings) -> str | None:
    """The subfolder name to use for single remixes, or None when the rule is off (Settings › Library)."""
    return dir_name(settings) if settings.get("remix_folder") else None
