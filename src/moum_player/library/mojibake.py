"""Garbled tag text ("mojibake") - detection and the suggested repair. Qt-free.

The usual case: a Japanese title was written as Shift_JIS (CP932) bytes into a tag that says
"Latin-1" (ID3 encoding 0, ID3v1, RIFF INFO), so every reader shows "ƒeƒXƒg" instead of "テスト".
The repair is exact: turn the shown characters back into the bytes they came from (Latin-1, or
Windows-1252 for the characters that table adds) and decode those bytes as they were meant.

`suggest(text)` returns the repaired text or None. It only suggests when
  * the text is entirely single-byte characters (anything else was decoded right - or is beyond
    repair), with at least two non-ASCII ones, and
  * the bytes decode strictly - as UTF-8 (UTF-8 read as Latin-1: "CafÃ©"), else as CP932 - and
  * the CP932 result contains real Japanese (kana / kanji / full-width forms) and no half-width
    katakana or control characters (Latin-1 accents between À and ß decode as half-width
    katakana: "Ölmüs" must not become katakana).
It never changes anything by itself: the import and "Fix garbled tags…" show the suggestion and
the user decides; the fix is stored in player.db (the file keeps its tags unless the user also
writes them).
"""
from __future__ import annotations

import re

FIELDS = ("title", "artist", "album", "album_artist", "genre")

_JAPANESE = re.compile(r"[぀-ヿ㐀-䶿一-鿿！-～　-〿]")
_HALFWIDTH_KANA = re.compile(r"[｡-ﾟ]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def _to_bytes(text: str) -> bytes | None:
    """The single bytes the characters were decoded from (Latin-1 / Windows-1252), or None."""
    out = bytearray()
    for ch in text:
        o = ord(ch)
        if o < 256:
            out.append(o)
            continue
        try:
            b = ch.encode("cp1252")
        except UnicodeEncodeError:
            return None
        if len(b) != 1:
            return None
        out += b
    return bytes(out)


def suggest(text: str) -> str | None:
    if not text or text.isascii():
        return None
    high = sum(1 for ch in text if ord(ch) > 127)
    if high < 2:
        return None
    raw = _to_bytes(text)
    if raw is None:
        return None
    try:
        u = raw.decode("utf-8")
    except UnicodeDecodeError:
        u = None
    if u is not None and u != text and not _CONTROL.search(u):
        return u.strip()
    try:
        j = raw.decode("cp932")
    except UnicodeDecodeError:
        return None
    if j == text or not _JAPANESE.search(j) or _HALFWIDTH_KANA.search(j) or _CONTROL.search(j):
        return None
    return j.strip()


def printable(text: str) -> str:
    """Garbled text as it can be shown: the control characters it usually contains (C0 / C1) become "?"."""
    return _CONTROL.sub("?", text or "")


def check(values: dict) -> dict[str, tuple[str, str]]:
    """{field: (shown, suggested)} for the text fields of `values` that look garbled."""
    out = {}
    for f in FIELDS:
        v = values.get(f)
        if isinstance(v, str):
            s = suggest(v)
            if s is not None and s != v:
                out[f] = (v, s)
    return out
