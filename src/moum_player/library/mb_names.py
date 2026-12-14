"""Script detection helpers. No Qt, no network.

Titles, album names and artist names are always taken exactly as the source gives them; this module only answers
"is this text Japanese?" for code that needs to know (the store album search).
"""
from __future__ import annotations

# kana: hiragana, katakana, katakana phonetic extensions, half-width katakana (the prolonged sound mark U+30FC and the
# middle dot U+30FB are inside the katakana block, but they also appear in Latin-script names, so alone they do not count)
_KANA = ((0x3041, 0x3096), (0x309D, 0x309F), (0x30A1, 0x30FA), (0x30FD, 0x30FF), (0x31F0, 0x31FF), (0xFF66, 0xFF9F))


def has_kana(text: str) -> bool:
    """True when `text` contains hiragana or katakana (so it is Japanese; kanji alone could be Chinese)."""
    return any(a <= ord(c) <= b for c in text or "" for a, b in _KANA)
