"""The names the album lookup searches with. No Qt, no network.

What the library calls an album is often not what a database calls it: "Random Access Memories - 10th Anniversary
Edition", "Album [Disc 1]", "アルバム 初回限定盤", full-width letters, a ripped CD's "V.A." as the artist. This module
makes the *search* forms of a name and an artist: the name as it is, then without edition / disc / catalogue-number
suffixes (width-normalised), and the artist as it is, with only its lead name ("A feat. B" -> "A"), or none ("Various
Artists" and its spellings are never searched as an artist). Only the search uses them; the library's own tags stay as
they are, and a candidate is still judged on the real values (album_lookup.score_release / confidence).
"""
from __future__ import annotations

import re
import unicodedata

VARIOUS_ALIASES = {"variousartists", "various", "va", "v.a.", "v.a", "variousartist", "オムニバス", "ヴァリアスアーティスト",
                   "ヴァリアスアーティスツ", "ヴァリアス・アーティスト", "ヴァリアス・アーティスツ", "variousinterprets",
                   "variousartistes", "variousinterpreters", "various artist",
                   "ヴァリアス", "様々なアーティスト", "いろいろなアーティスト", "いろんなアーティスト", "unknown artist", "unknown"}
_VARIOUS_KEYS = {re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", a).casefold()) for a in VARIOUS_ALIASES}

# the words that make a bracketed / trailing part an "edition" part
# a bare "version" / "ver." is not here: "X (Instrumental Version)" is another album; it counts only after one of these
_LATIN_EDITION = (r"deluxe|edition|anniversary|remaster(?:ed)?|limited|bonus|expanded|special|reissue|"
                  r"re-?release|collector'?s?|digipak|"
                  r"(?:deluxe|special|limited|expanded|japan(?:ese)?|anniversary|bonus|standard|regular)\s+(?:version|ver\.?)|"
                  r"disc\s*\d+|disk\s*\d+|"
                  r"cd\s*\d+|dvd|blu-?ray")
_JA_EDITION = r"初回|限定|通常盤|通常|盤|特典|付き|付|デラックス|エディション|リマスター|ボーナス|スペシャル|生産|期間|完全|ディスク\s*\d+|ｄｉｓｃ"
# Latin words only as whole words ("Forever" is not "ver.", "Unlimited" is not "limited")
_EDITION_WORDS = rf"(?<![A-Za-z])(?:{_LATIN_EDITION})(?![A-Za-z])|{_JA_EDITION}"
_BRACKET = re.compile(r"\s*[\(\[【〈<（［{]([^\)\]】〉>）］}]*)[\)\]】〉>）］}]")
_CATNO = re.compile(r"^[A-Z]{2,7}-?\d{3,7}[A-Z]?(?:[~\-/]\d+)?$")        # "ABCD-1234", not "Live 2019"
_DASH_TAIL = re.compile(rf"\s+[-–—:]\s*([^-–—:]*(?:{_EDITION_WORDS})[^-–—:]*)$", re.IGNORECASE)
_BARE_TAIL = re.compile(
    rf"\s+(?:(?:\d+(?:st|nd|rd|th)\s+)?(?:anniversary|deluxe|expanded|special|limited|collector'?s?|remaster(?:ed)?|"
    rf"bonus\s+track)(?:\s+(?:edition|version|ver\.?))?(?:\s+\d{{4}})?|(?:disc|disk|cd)\s*\d+|"
    rf"(?:initial|first)\s+(?:press|pressing)|(?:deluxe|special|limited|japan(?:ese)?)\s+(?:edition|version))$",
    re.IGNORECASE)
_JA_TAIL = re.compile(r"[\s　]*(?:初回限定盤|初回生産限定盤|完全生産限定盤|期間生産限定盤|期間限定盤|初回盤|通常盤|限定盤|"
                      r"初回限定版|通常版)(?:[\s　]*[A-Za-zＡ-Ｚ])?$")


def width(text: str) -> str:
    """Full-width letters / digits / spaces to half-width, half-width katakana to full-width (NFKC), trimmed."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip()


def _bracket_is_extra(inner: str) -> bool:
    s = inner.strip()
    return bool(s) and (bool(re.search(_EDITION_WORDS, s, re.IGNORECASE)) or bool(_CATNO.match(s)))


def strip_edition(name: str) -> str:
    """The album name without edition / disc / catalogue-number parts ("X (Deluxe Edition)", "X - 10th Anniversary
    Edition", "X [Disc 1]", "X 初回限定盤", "X [ABCD-1234]"). The name itself when nothing is left or when the whole name
    is such a word ("Disc 1")."""
    s = width(name)
    for _ in range(4):                                              # "X (Deluxe Edition) [Disc 1]"
        before = s
        s = _BRACKET.sub(lambda m: "" if _bracket_is_extra(m.group(1)) else m.group(0), s).strip()
        s = _JA_TAIL.sub("", s).strip()
        s = _DASH_TAIL.sub("", s).strip()
        s = _BARE_TAIL.sub("", s).strip()
        if s == before:
            break
    s = s.rstrip(" -–—:,.")
    return s if len(s) >= 2 else width(name)


def is_various(artist: str) -> bool:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", artist or "").casefold()) in _VARIOUS_KEYS


_LEAD_SPLIT = re.compile(r"\s*[（(\[]\s*(?:feat|ft|featuring|with|cv).*$|\s+(?:feat\.?|ft\.?|featuring)\s+.*$|"
                         r"\s+(?:vs\.?|x)\s+.*$|\s*[×、，]\s*.*$|[（(]\s*cv[.．:：].*$", re.IGNORECASE)


def lead_artist(artist: str) -> str:
    """"A feat. B" / "A × B" / "A、B" / "A (CV.B)" -> "A" (never empty)."""
    a = width(artist)
    out = _LEAD_SPLIT.sub("", a).strip()
    return out or a


def name_variants(name: str) -> list[str]:
    """The names to search, best first: as it is (width-normalised), then without the edition parts."""
    out: list[str] = []
    for v in (width(name), strip_edition(name)):
        if v and v.casefold() not in {x.casefold() for x in out}:
            out.append(v)
    return out


def artist_variants(artist: str) -> list[str | None]:
    """The artists to search with, best first; None = no artist filter. Various Artists (and "V.A.") is searched as
    "Various Artists" only, since that is how MusicBrainz credits a compilation."""
    a = width(artist)
    if not a:
        return [None]
    if is_various(a):
        return ["Various Artists", None]
    out: list[str | None] = [a]
    lead = lead_artist(a)
    if lead and lead.casefold() != a.casefold():
        out.append(lead)
    out.append(None)
    return out


def loose_words(name: str) -> list[str]:
    """The words of a name for a looser search (every word must be in the title): letters / kana / kanji / digits runs
    of at least two characters (one for a CJK character), up to six, the longest first."""
    words = re.findall(r"[^\W_]+", width(name))
    words = [w for w in words if len(w) >= 2 or re.match(r"[぀-ヿ一-鿿]", w)]
    uniq = list(dict.fromkeys(w.casefold() for w in words))
    return sorted(uniq, key=lambda w: -len(w))[:6]
