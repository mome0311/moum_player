"""Reading an artist credit: "Avicii feat. Aloe Blacc" -> main artist "Avicii", featured "Aloe Blacc".

One parser shared by the Artists page (Settings > Library > Group artists by) and by the album page's "main
artist" rule (library/cache.py `main_artist`). Display only: nothing here is ever written to a tag, a file,
player.db or moum deck's database.

Rules
  * Keywords, case-insensitive, with or without the dot, in brackets too: feat. / ft. / featuring / with / vs. /
    x / (the multiplication sign). The text before the first keyword is the main artist.
  * The text after it is split again on "&", ",", "and", "x" and the Japanese comma into the featured artists
    ("A feat. B & C, D" -> featured B, C, D).
  * "&" and "," without a keyword do NOT split by themselves: "Simon & Garfunkel" and "Earth, Wind & Fire" stay one
    artist. resolve() splits such a top-level credit ("," "、" "&" "＆" " and ") and groups it under the first name
    only on evidence from the whole library: the first name or another part stands alone somewhere ("Fred again.."
    has songs of its own), or the credit has three or more comma-separated names. The first name leads;
    the rest are "featured", and the song is the own song of every credited artist (no separate "appears on").
  * Names are trimmed (inner runs of spaces collapse to one); the grouping code merges names that only differ in
    case ("Avicii" / "AVICII") and shows the commonest spelling.

Exceptions (Settings > Library > Artist name exceptions)
  * "Don't split": names that must stay whole wherever they appear in a credit ("Tyler, the Creator").
  * "Also split on": exact credit strings that are split on "&" / "," / "and" too
    ("Avicii & Chris Martin" -> main "Avicii", featured "Chris Martin").
  * BUILTIN_DONT_SPLIT below is a short list of well-known names that would otherwise be cut. It is deliberately
    modest; the user's own list adds to it, and an "Also split on" entry for one of these names wins over it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Well-known names that contain a keyword (" x ", "with", "vs") or a separator the featured-part split would cut.
# Keep this short: anything else belongs in the user's own list.
BUILTIN_DONT_SPLIT: tuple[str, ...] = (
    "Lil Nas X",
    "Kids See Ghosts",
    "Florence + the Machine",
    "Florence and the Machine",
    "Tyler, the Creator",
    "Earth, Wind & Fire",
    "Crosby, Stills, Nash & Young",
    "Crosby, Stills & Nash",
    "Emerson, Lake & Palmer",
    "Peter, Paul and Mary",
    "Simon & Garfunkel",
    "Hall & Oates",
    "Mumford & Sons",
    "Echo & the Bunnymen",
    "Years & Years",
    "Of Monsters and Men",
    "Belle and Sebastian",
    "Dance With the Dead",
    "MAN WITH A MISSION",
    "Sleeping With Sirens",
    "Bob Marley & The Wailers",
    "Tom Petty and the Heartbreakers",
)

_KW = r"(?:(?:feat|ft|vs)\.\s*|(?:feat|ft|featuring|with|vs|x)\s+)"          # a keyword and what follows it
_OPEN = r"[（(\[［【]"
_CLOSE = ")）]］】"
_KW_RE = re.compile(rf"\s*{_OPEN}\s*{_KW}|\s+{_KW}|\s*×\s*", re.IGNORECASE)    # credit: the first guest marker
_FEAT_RE = re.compile(rf"\s*{_OPEN}\s*{_KW}|\s+{_KW}|\s*×\s*|\s*[&＆,，、]\s*|\s+(?:and|x)\s+", re.IGNORECASE)
_TOP_RE = re.compile(r"\s*[&＆,，、]\s*|\s+(?:and|x)\s+", re.IGNORECASE)         # separators that need "Also split on"
_FULL_RE = re.compile(rf"\s*{_OPEN}\s*{_KW}|\s+{_KW}|\s*×\s*|\s+(?:and|&)\s+|,\s+|[、，]", re.IGNORECASE)   # album rule
# top-level collaboration separators (a keyword is not needed): "," "、" "＆" and " & " / " and " with spaces
# (an unspaced "&" stays inside a name: "AC&DC", "R&B")
_COLLAB_RE = re.compile(r"\s*(?<!\d),(?!\d)\s*|\s*[，、＆]\s*|\s+&\s+|\s+and\s+", re.IGNORECASE)
_COMMA_RE = re.compile(r"\s*(?<!\d),(?!\d)\s*|[，、]")
_NEXT_MARK = re.compile(r"\s*(?:[&＆,，、]|(?:feat|ft|vs)\.|(?:feat|ft|featuring|with|vs)\s|and\s)", re.IGNORECASE)
_BRACKETED = re.compile(r"[（(\[［【][^)）\]］】]*[)）\]］】]")
_CLOSE_AT = re.compile(f"[{re.escape(_CLOSE)}]")
_OPEN_AT = re.compile(_OPEN)
_MASK = "\x01"


def name_key(name: str) -> str:
    """The identity of an artist name: spaces collapsed, case folded ("Avicii" == "AVICII")."""
    return " ".join(name.split()).casefold()


def clean_name(name: str) -> str:
    return " ".join(name.split())


def _unclose(s: str) -> str:
    """A guest name from "(feat. B)": drop the bracket that closed the credit (only when none was opened in it)."""
    s = s.strip()
    return s.rstrip(_CLOSE + " ") if not _OPEN_AT.search(s) else s


@dataclass(frozen=True, slots=True)
class Credit:
    main: str = ""
    featured: tuple[str, ...] = ()      # every other credited name (guests, collaborators): the song is theirs too


class ArtistRules:
    """The parser plus the user's exceptions. Immutable once built; results are cached per credit string."""

    def __init__(self, dont_split=(), also_split=(), builtin=BUILTIN_DONT_SPLIT):
        user_dont = {name_key(x) for x in dont_split if isinstance(x, str) and x.strip()}
        user_also = {name_key(x) for x in also_split if isinstance(x, str) and x.strip()}
        dont = ({name_key(x) for x in builtin} - user_also) | user_dont
        self.dont_split = tuple(sorted(dont, key=lambda k: (-len(k), k)))
        self.also_split = frozenset(user_also - user_dont)
        self._mask = (re.compile(r"(?<!\w)(?:%s)(?!\w)" % "|".join(re.escape(k) for k in self.dont_split),
                                 re.IGNORECASE) if self.dont_split else None)
        self._cache: dict[str, Credit] = {}
        self._main_full: dict[str, str] = {}
        self._standalone: frozenset[str] | None = None       # names seen alone in the library (set_library)
        self._resolved: dict[str, Credit] = {}

    # ---- masking: a protected name is hidden from the splitters ------------------------------------------------
    def _hide(self, s: str) -> tuple[str, list[str]]:
        if self._mask is None:
            return s, []
        saved: list[str] = []

        def sub(m: re.Match) -> str:
            saved.append(m.group(0))
            return f"{_MASK}{len(saved) - 1}{_MASK}"

        return self._mask.sub(sub, s), saved

    @staticmethod
    def _show(s: str, saved: list[str]) -> str:
        if saved and _MASK in s:
            s = re.sub(f"{_MASK}(\\d+){_MASK}", lambda m: saved[int(m.group(1))], s)
        return s

    # ---- parsing ------------------------------------------------------------------------------------------------
    def parse(self, credit: str) -> Credit:
        c = self._cache.get(credit)
        if c is None:
            c = self._cache[credit] = self._parse(credit)
        return c

    def _parse(self, credit: str) -> Credit:
        s = clean_name(credit).rstrip(" ,，、")                  # "Fred again..," -> "Fred again.." (dots stay)
        if not s:
            return Credit()
        masked, saved = self._hide(s)
        also = name_key(s) in self.also_split
        m = _KW_RE.search(masked)
        while m is not None and m.group(0).strip().casefold() == "x" and _NEXT_MARK.match(masked, m.end()):
            # a bare "x" that is part of a name ("Malcolm X feat. Y", "Planet X & Y"): the next marker decides
            m = _KW_RE.search(masked, m.end() - 1)
        if m:
            head, tail = masked[:m.start()], masked[m.end():]
            if _OPEN_AT.search(m.group(0)):                       # "(feat. B) rest": the guests end at the bracket
                close = _CLOSE_AT.search(tail)
                if close:
                    tail = tail[:close.start()] + "," + tail[close.end():]
        else:
            head, tail = masked, ""
        if also:
            parts = _TOP_RE.split(head)
            head, tail = parts[0], ",".join([*parts[1:], tail])
        main = self._show(head, saved).strip()
        if not main:
            return Credit(s)
        feats: list[str] = []
        seen = {name_key(main)}
        for part in _FEAT_RE.split(tail) if tail else ():
            f = _unclose(self._show(part, saved))
            if _BRACKETED.fullmatch(f):                                  # "[Live]" after the closing bracket
                continue
            k = name_key(f)
            if k and k not in seen:
                seen.add(k)
                feats.append(f)
        return Credit(main, tuple(feats))

    # ---- library-wide evidence: a top-level "A & B" / "A, B, C" is a collaboration, not one name -----------------
    def _parts(self, text: str, regex=_COLLAB_RE) -> list[str]:
        masked, saved = self._hide(text)
        return [clean_name(self._show(p, saved)) for p in regex.split(masked) if p and p.strip()]

    def set_library(self, credits) -> None:
        """Collect the names that stand alone in the library (a credit with no separator, or the lead of a
        "feat." credit). Call once per library change; resolve() then groups collaborations under the lead."""
        alone: set[str] = set()
        for c in set(credits):
            main = self.parse(c).main
            if main and len(self._parts(main)) < 2:
                alone.add(name_key(main))
        self._standalone = frozenset(alone)
        self._resolved = {}
        self._main_full = {}

    @property
    def has_library(self) -> bool:
        return self._standalone is not None

    def resolve(self, credit: str) -> Credit:
        """parse() plus the collaboration rule: "A & B", "A, B" or "A and B" is A's song with B as a partner when
        A or B stands alone elsewhere in the library, or the credit has three or more comma-separated names.
        Without library evidence (set_library not called) it is just parse()."""
        if self._standalone is None:
            return self.parse(credit)
        c = self._resolved.get(credit)
        if c is None:
            c = self._resolved[credit] = self._resolve(credit)
        return c

    def _resolve(self, credit: str) -> Credit:
        base = self.parse(credit)
        if not base.main:
            return base
        parts = self._parts(base.main)
        if len(parts) < 2:
            return base
        keys = [name_key(p) for p in parts]
        alone = self._standalone
        if not (any(k in alone for k in keys) or len(self._parts(base.main, _COMMA_RE)) >= 3):
            return base
        seen = {keys[0]}
        feats: list[str] = []
        for f in (*parts[1:], *base.featured):
            k = name_key(f)
            if k and k not in seen:
                seen.add(k)
                feats.append(f)
        return Credit(parts[0], tuple(feats))

    def main_artist(self, name: str, feat_only: bool = False) -> str:
        """The lead artist of a credit; display-only. feat_only: cut at a guest marker only (keeps "Earth, Wind &
        Fire"); otherwise "&" / "," / "and" cut too (the album page's last resort)."""
        if feat_only:
            return self.resolve(name).main or name.strip()
        m = self._main_full.get(name)
        if m is None:
            s = clean_name(name)
            masked, saved = self._hide(s)
            m = self._show(_FULL_RE.split(masked, maxsplit=1)[0], saved).strip() or name.strip()
            self._main_full[name] = m
        return m


DEFAULT_RULES = ArtistRules()
_active = DEFAULT_RULES


def set_active_rules(rules: ArtistRules | None) -> None:
    """The rules `main_artist` (the album page) uses: the same exceptions as the Artists page."""
    global _active
    _active = rules or DEFAULT_RULES


def active_rules() -> ArtistRules:
    return _active


def parse_credit(name: str) -> Credit:
    return _active.parse(name)


def main_artist(name: str, feat_only: bool = False) -> str:
    return _active.main_artist(name, feat_only)
