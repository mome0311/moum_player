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
_DECK_ATTRS = ("title", "artist", "album", "genre", "track_number", "year", "disc_number")
_MAP = (("title", "title"), ("artist", "artist"), ("album", "album"), ("genre", "genre"),
        ("track_number", "track_no"), ("year", "year"), ("disc_number", "disc_number"))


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
    t.disc_total = 0
    t.album_artist = t.tag_album_artist
    if t.deck_added is not None:
        t.added_at, t.deck_added = t.deck_added, None
    t.purchase_date = t.currency = ""
    t.price = None
    t.label, t.catalog_no = t.tag_label, t.tag_catalog_no
    t.composer, t.comment = t.tag_composer, t.tag_comment


def _has_purchase(t: Track) -> bool:
    return bool(t.purchase_date or t.price is not None or t.currency or t.label != t.tag_label
                or t.catalog_no != t.tag_catalog_no or t.composer != t.tag_composer or t.comment != t.tag_comment)


def apply_one(t: Track, o: Override | None, art_files: dict[int, str] | None = None) -> None:
    """Set `t`'s shown values from deck's + `o` (None = deck's only)."""
    restore(t)
    if o is None:
        return
    if o.disc_total:
        t.disc_total = o.disc_total
    if any(getattr(o, f) is not None for _a, f in _MAP):
        t.deck = tuple(getattr(t, a) for a in _DECK_ATTRS)
        for a, f in _MAP:
            v = getattr(o, f)
            if v is None:
                continue
            if a in ("track_number", "year", "disc_number"):
                v = v or None                      # 0 = emptied on purpose
            setattr(t, a, v)
    t.album_artist = o.album_artist or t.tag_album_artist
    t.source = o.source or ""
    if o.artwork_id is not None and art_files:
        t.art_file = art_files.get(o.artwork_id, "")
    if o.added_at:
        t.deck_added, t.added_at = t.added_at, o.added_at
    t.purchase_date = o.purchase_date or ""
    t.price = o.price
    t.currency = o.currency or ""
    if o.label is not None:
        t.label = o.label
    if o.catalog_no is not None:
        t.catalog_no = o.catalog_no
    if o.composer is not None:
        t.composer = o.composer
    if o.comment is not None:
        t.comment = o.comment


def apply(tracks: list[Track], overrides: dict[str, Override],
          art_files: dict[int, str] | None = None) -> tuple[list[Track], list[Track]]:
    """Apply all overrides; returns (visible, removed). Paths are only normalised when there is
    something to look up (a library without player data costs nothing)."""
    if not overrides:
        for t in tracks:
            if (t.deck is not None or t.disc_total or t.source or t.album_artist != t.tag_album_artist or t.art_file
                    or t.deck_added is not None or _has_purchase(t)):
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
        elif f in ("track_no", "year", "disc_no"):
            attr, dk = {"track_no": ("track_no", "track_number"), "year": ("year", "year"),
                        "disc_no": ("disc_number", "disc_number")}[f]
            d = deck[dk]
            v = v or None
            o.__setattr__(attr, None if v == d else (v if v is not None else 0))
        elif f == "disc_total":
            o.disc_total = v or None             # file-only value: deck has none, so "empty" = not set
        elif f in ("title", "artist", "album", "genre"):
            d = deck[f] or ""
            o.__setattr__(f, None if (v or "") == d else (v or ""))
        elif f in ("label", "catalog_no"):
            d = (t.tag_label if f == "label" else t.tag_catalog_no) or ""
            o.__setattr__(f, None if (v or "").strip() == d else (v or "").strip())
        elif f in ("composer", "comment"):
            d = (t.tag_composer if f == "composer" else t.tag_comment) or ""
            o.__setattr__(f, None if (v or "").strip() == d else (v or "").strip())
        elif f == "purchase_date":
            o.purchase_date = (v or "").strip() or None
        elif f == "price":
            o.price = None if v is None or v == "" else float(v)
        elif f == "currency":
            o.currency = v if v and v != "JPY" else None
    if o.price is None:
        o.currency = None
    return o


def parse_price(text: str) -> tuple[float | None, str | None]:
    """'¥1,500' / '1500' / '$9.99' / '9.99 USD' / '€12' -> (amount, currency or None); ('', None) -> (None, None).
    Raises ValueError for text that is not a price."""
    s = (text or "").strip()
    if not s:
        return None, None
    cur = None
    for sym, code in (("¥", "JPY"), ("￥", "JPY"), ("$", "USD"), ("€", "EUR"), ("£", "GBP")):
        if sym in s:
            cur, s = code, s.replace(sym, "")
    up = s.upper()
    for code in ("JPY", "USD", "EUR", "GBP", "YEN", "円"):
        if code in up:
            cur, up = ("JPY" if code in ("YEN", "円") else code), up.replace(code, "")
    s = up.replace(",", "").replace(" ", "")
    v = float(s)
    if v < 0:
        raise ValueError(text)
    return v, cur


def format_price(price: float | None, currency: str = "") -> str:
    """¥1,500 / $9.99 / €12.00 / £3.50; '' when there is no price."""
    if price is None:
        return ""
    cur = currency or "JPY"
    if cur == "JPY":
        return f"¥{price:,.0f}"
    sym = {"USD": "$", "EUR": "€", "GBP": "£"}.get(cur, "")
    return f"{sym}{price:,.2f}" if sym else f"{price:,.2f} {cur}"


def parse_date(text: str) -> str:
    """'2024-03-05' / '2024/3/5' / '2024.3.5' / '20240305' -> '2024-03-05'; '' -> ''. Raises ValueError."""
    import datetime
    import re

    s = (text or "").strip()
    if not s:
        return ""
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s) or re.fullmatch(r"(\d{4})(\d{2})(\d{2})", s)
    if not m:
        raise ValueError(text)
    return datetime.date(int(m[1]), int(m[2]), int(m[3])).isoformat()
