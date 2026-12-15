"""The one place that writes tags (and the front cover) into the music files, with mutagen.

Used by Edit properties / Edit album, Merge artist names, the online tag / cover tools and the bulk
"Write tags to files". The setting "write_tags" (default on) decides whether the callers write at all.

Fields (priority 1): title, artist, album_artist, album, genre, year, track_no, disc_no, cover.
(priority 2): bpm, key, label, catalog_no, composer, comment (U-9), compilation, and the MusicBrainz ids that make a later lookup exact:
mb_release_id, mb_group_id (Picard's "MusicBrainz Album Id" / "MusicBrainz Release Group Id") and barcode.  Not written, because iTunes and friends have no
tag for them: purchase date, price, currency, source, added date.

  MP3          ID3v2.3, UTF-16 text (what iTunes / Windows read); TCMP, TBPM, TKEY, TPUB, TXXX:CATALOGNUMBER, APIC,
               TXXX:MusicBrainz Album Id / MusicBrainz Release Group Id / BARCODE
  AIFF / WAV   the same ID3 frames in the file's ID3 chunk
  M4A / MP4    iTunes atoms (trkn / disk hold the totals, cpil, tmpo, ----:com.apple.iTunes:*, covr)
  FLAC         Vorbis comments + a front-cover PICTURE block
  OGG / Opus   Vorbis comments + METADATA_BLOCK_PICTURE

A value of None / "" / 0 removes that tag; a key that is not in `values` is left alone. Every other
tag / frame stays as it is and the audio is never touched: the file is copied next to itself, the copy
is tagged and then atomically put in place of the original (so the modification time moves on and moum
deck re-reads the file). A failure raises TagWriteError with a short reason; the original is intact.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
import sys
import threading
from pathlib import Path

FIELDS = ("title", "artist", "album_artist", "album", "genre", "year", "track_no", "track_total", "disc_no",
          "disc_total", "bpm", "key", "label", "catalog_no", "compilation", "mb_release_id", "mb_group_id", "barcode",
          "composer", "comment")
_STR = ("title", "artist", "album_artist", "album", "genre", "key", "label", "catalog_no", "mb_release_id",
        "mb_group_id", "barcode", "composer", "comment")
# the freeform tags of the MusicBrainz ids: writer field -> (the name written, the names read - lower case)
_FREE = {"mb_release_id": ("MusicBrainz Album Id", ("musicbrainz album id", "musicbrainz_albumid")),
         "mb_group_id": ("MusicBrainz Release Group Id", ("musicbrainz release group id", "musicbrainz_releasegroupid")),
         "barcode": ("BARCODE", ("barcode", "upc", "ean"))}
_INT = ("year", "track_no", "track_total", "disc_no", "disc_total")
SUPPORTED = (".mp3", ".aiff", ".aif", ".aifc", ".wav", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".mp4", ".alac")
_ID3_EXT = (".mp3", ".aiff", ".aif", ".aifc", ".wav")
_MP4_EXT = (".m4a", ".mp4", ".alac")
VARIOUS = ("various artists", "various", "va", "v.a.", "v/a", "ヴァリアス・アーティスト", "オムニバス")
_ITUNES = "----:com.apple.iTunes:"


class TagWriteError(Exception):
    pass


_file_guard: tuple | None = None       # (hold(path), release(path)) from the player: see set_file_guard


def set_file_guard(hold=None, release=None) -> None:
    """The player's hold_file / release_file (audio/engine.py): called around the moment a written copy
    replaces the music file, so a song that is playing or prefetched does not keep the file open (Windows
    refuses to replace an open file). Both may be called from a worker thread. No arguments = none."""
    global _file_guard
    _file_guard = (hold, release) if hold is not None and release is not None else None


def _guard_hold(p: Path) -> None:
    g = _file_guard
    if g is not None:
        try:
            g[0](str(p))
        except Exception:  # noqa: BLE001 - the write still runs; at worst it reports the file as locked
            pass


def _guard_release(p: Path) -> None:
    g = _file_guard
    if g is not None:
        try:
            g[1](str(p))
        except Exception:  # noqa: BLE001
            pass


def can_write(path: str | Path) -> bool:
    return Path(path).suffix.lower() in SUPPORTED


def _norm(vals: dict) -> dict:
    out = {}
    for k, v in vals.items():
        if k in _STR:
            out[k] = "" if v is None else str(v).strip()
        elif k in _INT:
            try:
                out[k] = int(v) if v not in (None, "") else 0
            except (TypeError, ValueError):
                out[k] = 0
        elif k == "bpm":
            try:
                out[k] = float(v) if v not in (None, "", 0) else 0.0
            except (TypeError, ValueError):
                out[k] = 0.0
        elif k == "compilation":
            out[k] = bool(v)
    return out


def _bpm_text(v: float) -> str:
    return str(int(round(v))) if abs(v - round(v)) < 0.005 else f"{v:.2f}"


def _mime(data: bytes) -> str:
    return "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"


def _ints(raw) -> tuple[int, int]:
    """'3/12' / '3' / (3, 12) / 3 -> (3, 12 or 0)."""
    if isinstance(raw, list):
        raw = raw[0] if raw else ""
    if isinstance(raw, tuple):                          # MP4 trkn / disk
        return int(raw[0] or 0), (int(raw[1] or 0) if len(raw) > 1 else 0)
    a, _, b = str(raw).partition("/")

    def num(s: str) -> int:
        s = s.strip()
        return int(s) if s.isdecimal() and s.isascii() and len(s) < 9 else 0
    return num(a), num(b)


# ---- reading ----------------------------------------------------------------------------------------------------
def _open(p: Path, ext: str | None = None):
    import mutagen

    ext = ext or p.suffix.lower()
    try:
        if ext == ".mp3":
            from mutagen.mp3 import MP3 as K
        elif ext == ".wav":
            from mutagen.wave import WAVE as K
        elif ext in (".aiff", ".aif", ".aifc"):
            from mutagen.aiff import AIFF as K
        elif ext in _MP4_EXT:
            from mutagen.mp4 import MP4 as K
        else:
            audio = mutagen.File(str(p))
            if audio is None:
                raise TagWriteError("unknown file format")
            return audio
        return K(str(p))
    except TagWriteError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise TagWriteError(f"cannot be read: {exc}") from exc


def _front_cover(audio, ext: str) -> bytes:
    try:
        if ext in _ID3_EXT:
            if audio.tags is None:
                return b""
            pics = audio.tags.getall("APIC")
            best = next((a for a in pics if a.type == 3), pics[0] if pics else None)
            return bytes(best.data) if best else b""
        if ext in _MP4_EXT:
            covr = (audio.tags or {}).get("covr") or []
            return bytes(covr[0]) if covr else b""
        if hasattr(audio, "pictures") and audio.pictures:       # FLAC
            best = next((x for x in audio.pictures if x.type == 3), audio.pictures[0])
            return bytes(best.data)
        vals = (audio.tags or {}).get("metadata_block_picture") or []        # Ogg / Opus
        if vals:
            from mutagen.flac import Picture

            return bytes(Picture(base64.b64decode(vals[0])).data)
    except Exception:  # noqa: BLE001
        pass
    return b""


def _read_free(tg, ext: str) -> dict:
    """The freeform tags of _FREE ("" = none). A name is matched without regard to case."""
    out = {k: "" for k in _FREE}
    if tg is None:
        return out
    try:
        for key in list(tg.keys()):
            if ext in _ID3_EXT:
                if not str(key).startswith("TXXX:"):
                    continue
                name, val = str(key)[5:], tg[key].text
            elif ext in _MP4_EXT:
                if not str(key).startswith(_ITUNES):
                    continue
                name, val = str(key)[len(_ITUNES):], tg[key]
            else:
                name, val = str(key), tg[key]
            for field, (_w, names) in _FREE.items():
                if not out[field] and name.lower() in names and val:
                    v = val[0] if isinstance(val, (list, tuple)) else val
                    out[field] = (v.decode("utf-8", "ignore") if isinstance(v, (bytes, bytearray)) else str(v)).strip()
    except Exception:  # noqa: BLE001 - a malformed tag reads as empty
        pass
    return out


def _canon(audio, ext: str) -> dict:
    """The file's values of FIELDS (empty = 0 / "" / False) plus `cover_sha` ("" = no cover)."""
    from . import tags as T

    ft = T.FileTags()
    tg = audio.tags
    out = {k: "" for k in _STR}
    out.update({k: 0 for k in _INT})
    out.update(bpm=0.0, compilation=False)
    if tg is not None:
        try:
            if ext in _ID3_EXT:
                T._from_id3(tg, ft)

                def get(f):
                    fr = tg.getall(f)
                    return T._text(fr[0]) if fr else ""
                out["track_no"], out["track_total"] = _ints(get("TRCK"))
                out["disc_no"], out["disc_total"] = _ints(get("TPOS"))
                out["compilation"] = get("TCMP").strip() == "1"
            elif ext in _MP4_EXT:
                T._from_mp4(tg, ft)
                for key, a, b in (("trkn", "track_no", "track_total"), ("disk", "disc_no", "disc_total")):
                    v = tg.get(key)
                    if v:
                        out[a], out[b] = _ints(v[0])
                out["compilation"] = bool(tg.get("cpil"))
            else:
                T._from_vorbis(tg, ft)

                def get(*ks):
                    for k in ks:
                        v = tg.get(k)
                        if v:
                            return T._text(v)
                    return ""
                out["track_no"], out["track_total"] = _ints(get("tracknumber", "track"))
                out["disc_no"], out["disc_total"] = _ints(get("discnumber", "disc"))
                tt, dt = _ints(get("tracktotal", "totaltracks"))[0], _ints(get("disctotal", "totaldiscs"))[0]
                out["track_total"] = out["track_total"] or tt
                out["disc_total"] = out["disc_total"] or dt
                out["compilation"] = get("compilation").strip() == "1"
        except Exception:  # noqa: BLE001 - a malformed tag reads as empty
            pass
    for k in ("title", "artist", "album_artist", "album", "genre", "key", "label", "catalog_no", "composer", "comment"):
        out[k] = getattr(ft, k) or ""
    out.update(_read_free(tg, ext))
    if tg is not None:                  # tags.py falls back to the album artist for a missing artist: not here
        try:
            if ext in _ID3_EXT:
                fr = tg.getall("TPE1")
                out["artist"] = T._text(fr[0]) if fr else ""
            elif ext in _MP4_EXT:
                out["artist"] = T._text(tg.get("\xa9ART"))
            else:
                out["artist"] = T._text(tg.get("artist"))
        except Exception:  # noqa: BLE001
            pass
    out["year"] = ft.year or 0
    out["bpm"] = float(ft.bpm or 0.0)
    cov = _front_cover(audio, ext)
    out["cover_sha"] = hashlib.sha1(cov).hexdigest() if cov else ""
    return out


def read_values(path: str | Path) -> dict:
    """What the file holds now (typed, see `_canon`). Raises TagWriteError."""
    p = Path(path)
    if not can_write(p):
        raise TagWriteError(f"{p.suffix or 'this'} files are not supported")
    return _canon(_open(p), p.suffix.lower())


def read_cover(path: str | Path) -> bytes | None:
    """The front cover (JPEG / PNG bytes) the file holds, or None. Raises TagWriteError when unreadable."""
    p = Path(path)
    if not can_write(p):
        raise TagWriteError(f"{p.suffix or 'this'} files are not supported")
    return _front_cover(_open(p), p.suffix.lower()) or None


def read_tags(path: str | Path) -> dict:
    """The fields as strings ("" = empty); tests / diagnostics."""
    v = read_values(path)
    out = {}
    for k, x in v.items():
        out[k] = x if k in ("compilation", "cover_sha") else ("" if not x else str(x))
    return out


# ---- writing ----------------------------------------------------------------------------------------------------
def _same(k: str, new, cur) -> bool:
    if k == "bpm":
        return (not new and not cur) or (bool(new) and bool(cur) and abs(new - cur) < 0.5)
    return new == cur


_PATH_LOCKS: dict[str, threading.Lock] = {}
_PATH_LOCKS_LOCK = threading.Lock()


def _path_lock(p: Path) -> threading.RLock:
    """One lock per file: two writes to the same song (an online tool in a worker and the edit dialog) run one
    after the other, and the second one reads what the first one wrote (review B17)."""
    key = os.path.normcase(os.path.abspath(str(p)))
    with _PATH_LOCKS_LOCK:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            lock = _PATH_LOCKS[key] = threading.RLock()    # write_files holds it across its read and the write
        return lock


def write_tags(path: str | Path, values: dict, cover: bytes | None = None, drop_cover: bool = False,
               date_raw: str | None = None, current: dict | None = None) -> bool:
    """See _write_tags; writes to the same file never overlap."""
    with _path_lock(Path(path)):
        return _write_tags(path, values, cover, drop_cover, date_raw, current)


def _write_tags(path: str | Path, values: dict, cover: bytes | None = None, drop_cover: bool = False,
                date_raw: str | None = None, current: dict | None = None) -> bool:
    """Write `values` (keys of FIELDS) and, when given, the front `cover` (JPEG / PNG bytes) into the file.
    `drop_cover` removes the front cover instead. Only what differs from the file is written. True = the file was rewritten, False = nothing to change.
    A changed year replaces only the year part of a full date tag ("2019-05-12" -> "2020-05-12"); `date_raw` (used
    by the undo) is a full date written as it is when its year is the year being written.
    `current`: the file's canonical values, already read under this file's lock (write_files reads them for the
    undo log; the file is not parsed twice - review B16).
    Raises TagWriteError."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext not in SUPPORTED:
        raise TagWriteError(f"{ext or 'this'} files are not supported")
    vals = _norm({k: v for k, v in values.items() if k in FIELDS})
    if not vals and not cover and not drop_cover:
        return False
    if not p.is_file():
        raise TagWriteError("the file was not found")
    if not os.access(p, os.W_OK):
        raise TagWriteError("the file is read-only")
    try:
        cur = current if current is not None else _canon(_open(p), ext)
        totals = {"track_total": vals.get("track_total", cur["track_total"]),
                  "disc_total": vals.get("disc_total", cur["disc_total"])}
        vals = {k: v for k, v in vals.items() if not _same(k, v, cur[k])}
        for n, tot in (("track_no", "track_total"), ("disc_no", "disc_total")):
            if n in vals or tot in vals:                    # a pair is written together
                vals.setdefault(n, cur[n])
                vals[tot] = totals[tot]
            else:
                vals.pop(tot, None)
        if cover and hashlib.sha1(cover).hexdigest() == cur["cover_sha"]:
            cover = None
        if drop_cover and not cur["cover_sha"]:
            drop_cover = False
        if not vals and not cover and not drop_cover:
            return False
        import tempfile

        # a name of its own (not an audio extension: no scanner picks it up), never shared with another write
        fd, tmp_name = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".moum-tmp", dir=p.parent)
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            shutil.copyfile(p, tmp)
            _keep_file_info(p, tmp)
            if date_raw and vals.get("year") and str(date_raw).strip()[:4] == str(vals["year"]):
                vals["_date"] = str(date_raw).strip()
            _write_file(tmp, ext, vals, cover, drop_cover)
            _guard_hold(p)                                  # the player lets go of the file if it is playing
            try:
                os.replace(tmp, p)
            except PermissionError as exc:
                raise TagWriteError("the file is locked by another app") from exc
            finally:
                _guard_release(p)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
    except TagWriteError:
        raise
    except PermissionError as exc:
        raise TagWriteError("no permission to write here (read-only or locked)") from exc
    except Exception as exc:  # noqa: BLE001 - mutagen raises many kinds
        raise TagWriteError(str(exc) or exc.__class__.__name__) from exc
    return True


def _keep_file_info(src: Path, tmp: Path) -> None:
    """The rewritten file keeps the original's permission bits (mkstemp makes the copy readable by its owner only:
    review N3) and, on Windows, its creation date, which some tools show as the date added (review B23). Best
    effort: a failure here never stops the write."""
    try:
        shutil.copymode(src, tmp)
    except OSError:
        pass
    if sys.platform == "win32":
        try:
            _copy_creation_time(src, tmp)
        except Exception:  # noqa: BLE001
            pass


def _copy_creation_time(src: Path, dst: Path) -> None:
    import ctypes
    from ctypes import wintypes

    st = os.stat(src)
    ns = getattr(st, "st_birthtime_ns", None) or st.st_ctime_ns     # Windows: st_ctime is the creation time
    ticks = ns // 100 + 116444736000000000                          # 100 ns steps since 1601-01-01
    ft = wintypes.FILETIME(ticks & 0xFFFFFFFF, ticks >> 32)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                wintypes.DWORD, wintypes.HANDLE)
    k32.SetFileTime.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME),
                                ctypes.POINTER(wintypes.FILETIME))
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    h = k32.CreateFileW(str(dst), 0x100, 0x7, None, 3, 0x80, None)  # FILE_WRITE_ATTRIBUTES, share all, OPEN_EXISTING
    if h in (None, wintypes.HANDLE(-1).value):
        return
    try:
        k32.SetFileTime(h, ctypes.byref(ft), None, None)
    finally:
        k32.CloseHandle(h)


def _write_file(tmp: Path, ext: str, vals: dict, cover: bytes | None, drop_cover: bool = False) -> None:
    audio = _open(tmp, ext)
    if drop_cover:
        _drop_front(audio, ext)
    if ext in _ID3_EXT:
        _set_id3(audio, vals, cover)
        _to_v23(audio.tags)
        audio.save(v2_version=3)
    elif ext in _MP4_EXT:
        _set_mp4(audio, vals, cover)
        audio.save()
    else:
        _set_vorbis(audio, vals, cover)
        audio.save()


# frames that only exist in ID3v2.4 (sort names, ReplayGain, dates ...): mutagen would drop them when it makes the
# tag v2.3, so they are put back (off spec, but readers ignore what they do not know and nothing is lost)
_V24_KEEP = ("TSOA", "TSOP", "TSOT", "TSST", "TMOO", "RVA2", "TDRL", "TDTG", "TPRO", "TDEN", "ASPI", "EQU2", "SEEK",
             "SIGN", "TIPL", "TMCL", "TDOR")


def _to_v23(tags) -> None:
    """Make the tag ID3v2.3: TDRC -> TYER / TDAT, TDOR -> TORY ... (text is written as UTF-16 by mutagen)."""
    keep = [f for k in _V24_KEEP for f in tags.getall(k)]
    tags.update_to_v23()
    for f in keep:
        tags.add(f)


def _drop_front(audio, ext: str) -> None:
    """Take the front cover out (other pictures stay)."""
    t = audio.tags
    if t is None:
        return
    if ext in _ID3_EXT:
        for key in [k for k, f in t.items() if k.startswith("APIC") and f.type == 3]:
            del t[key]
    elif ext in _MP4_EXT:
        t.pop("covr", None)
    elif hasattr(audio, "pictures"):
        keep = [x for x in audio.pictures if x.type != 3]
        audio.clear_pictures()
        for x in keep:
            audio.add_picture(x)
    elif "metadata_block_picture" in t:
        from mutagen.flac import Picture

        keep = []
        for raw in t["metadata_block_picture"]:
            try:
                if Picture(base64.b64decode(raw)).type == 3:
                    continue
            except Exception:  # noqa: BLE001
                pass
            keep.append(raw)
        if keep:
            t["metadata_block_picture"] = keep
        else:
            del t["metadata_block_picture"]


_FULL_DATE = re.compile(r"^(\d{4})([-/T. ]\d.*)$")


def _swap_year(old: str, year: int) -> str:
    """The new value of a date tag when only the year changes: a full date ("2019-05-12", "2019-05") keeps its
    month / day / time and gets the new year; a bare year (or nothing / junk) becomes the bare new year."""
    m = _FULL_DATE.match((old or "").strip())
    return f"{year}{m.group(2)}" if m else str(year)


def _raw_date(audio, ext: str) -> str:
    """The date tag exactly as stored ("2019-05-12"), "" when there is none."""
    tg = audio.tags
    try:
        if tg is None:
            return ""
        if ext in _ID3_EXT:
            fr = tg.getall("TDRC")
            return str(fr[0].text[0]) if fr and fr[0].text else ""
        if ext in _MP4_EXT:
            v = tg.get("\xa9day") or []
            return str(v[0]) if v else ""
        for k in ("date", "year"):
            if tg.get(k):
                return str(tg[k][0])
    except Exception:  # noqa: BLE001
        pass
    return ""


def _pair(n: int, total: int) -> str:
    return f"{n}/{total}" if total else str(n)


def _set_id3(audio, vals: dict, cover: bytes | None) -> None:
    from mutagen import id3

    if audio.tags is None:
        audio.add_tags()
    t = audio.tags

    def put(frame: str, text: str, **kw) -> None:
        t.delall(frame)
        if text:
            t.add(getattr(id3, frame.split(":")[0])(encoding=1, text=[text], **kw))

    simple = {"title": "TIT2", "artist": "TPE1", "album_artist": "TPE2", "album": "TALB", "genre": "TCON",
              "key": "TKEY", "label": "TPUB", "composer": "TCOM"}
    for k, frame in simple.items():
        if k in vals:
            put(frame, vals[k])
    if "comment" in vals:            # the song's comment(s); iTunes' own iTunNORM / iTunSMPB ... comments stay
        for key in [k for k, f in t.items() if k.startswith("COMM") and not str(getattr(f, "desc", "")).startswith("iTun")]:
            del t[key]
        if vals["comment"]:
            t.add(id3.COMM(encoding=1, lang="eng", desc="", text=[vals["comment"]]))
    if "label" in vals:
        t.delall("TXXX:LABEL")
    if "catalog_no" in vals:
        t.delall("TXXX:CATALOG NUMBER")
        t.delall("TXXX:CATALOG #")
    if "year" in vals:
        old = t.getall("TDRC")
        old_txt = str(old[0].text[0]) if old and old[0].text else ""
        t.delall("TDRC")
        t.delall("TYER")
        if vals["year"]:
            t.add(id3.TDRC(encoding=1, text=[vals.get("_date") or _swap_year(old_txt, vals["year"])]))
    if "track_no" in vals:
        put("TRCK", _pair(vals["track_no"], vals.get("track_total", 0)) if vals["track_no"] else "")
    if "disc_no" in vals:
        put("TPOS", _pair(vals["disc_no"], vals.get("disc_total", 0)) if vals["disc_no"] else "")
    if "bpm" in vals:
        put("TBPM", str(int(round(vals["bpm"]))) if vals["bpm"] else "")
    if "compilation" in vals:
        put("TCMP", "1" if vals["compilation"] else "")
    if "catalog_no" in vals:
        t.delall("TXXX:CATALOGNUMBER")
        if vals["catalog_no"]:
            t.add(id3.TXXX(encoding=1, desc="CATALOGNUMBER", text=[vals["catalog_no"]]))
    for k, (name, names) in _FREE.items():
        if k in vals:
            for key in [x for x in t.keys() if str(x).startswith("TXXX:") and str(x)[5:].lower() in names]:
                del t[key]
            if vals[k]:
                t.add(id3.TXXX(encoding=1, desc=name, text=[vals[k]]))
    if cover:
        for key in [k for k, f in t.items() if k.startswith("APIC") and f.type == 3]:
            del t[key]
        t.add(id3.APIC(encoding=1, mime=_mime(cover), type=3, desc="front", data=cover))


def _set_mp4(audio, vals: dict, cover: bytes | None) -> None:
    from mutagen.mp4 import MP4Cover, MP4FreeForm

    if audio.tags is None:
        audio.add_tags()
    t = audio.tags

    def put(atom: str, value) -> None:
        if value in ("", None, 0, False, []):
            t.pop(atom, None)
        else:
            t[atom] = [value] if not isinstance(value, list) else value
    simple = {"title": "\xa9nam", "artist": "\xa9ART", "album_artist": "aART", "album": "\xa9alb", "genre": "\xa9gen",
              "composer": "\xa9wrt", "comment": "\xa9cmt"}
    for k, atom in simple.items():
        if k in vals:
            put(atom, vals[k])
    if "year" in vals:
        old = t.get("\xa9day") or []
        put("\xa9day", (vals.get("_date") or _swap_year(str(old[0]) if old else "", vals["year"]))
            if vals["year"] else "")
    if "track_no" in vals:
        put("trkn", (vals["track_no"], vals.get("track_total", 0)) if vals["track_no"] else "")
    if "disc_no" in vals:
        put("disk", (vals["disc_no"], vals.get("disc_total", 0)) if vals["disc_no"] else "")
    if "bpm" in vals:
        put("tmpo", int(round(vals["bpm"])) if vals["bpm"] else 0)
    if "compilation" in vals:
        put("cpil", True if vals["compilation"] else False)
    for k, alias in (("label", "publisher"), ("catalog_no", "CATALOG")):
        if k in vals:
            t.pop(_ITUNES + alias, None)
    for k, name in (("key", "initialkey"), ("label", "LABEL"), ("catalog_no", "CATALOGNUMBER")):
        if k in vals:
            put(_ITUNES + name, MP4FreeForm(vals[k].encode("utf-8")) if vals[k] else "")
    for k, (name, names) in _FREE.items():
        if k in vals:
            for key in [x for x in t.keys() if str(x).startswith(_ITUNES) and str(x)[len(_ITUNES):].lower() in names]:
                del t[key]
            if vals[k]:
                t[_ITUNES + name] = [MP4FreeForm(vals[k].encode("utf-8"))]
    if cover:
        fmt = MP4Cover.FORMAT_PNG if _mime(cover) == "image/png" else MP4Cover.FORMAT_JPEG
        t["covr"] = [MP4Cover(cover, imageformat=fmt)] + list(t.get("covr") or [])[1:]


def _set_vorbis(audio, vals: dict, cover: bytes | None) -> None:
    from mutagen.flac import FLAC, Picture

    if audio.tags is None:
        audio.add_tags()
    t = audio.tags

    def put(key: str, text: str) -> None:
        if text:
            t[key] = [text]
        elif key in t:
            del t[key]
    old_date = ""
    if "year" in vals:
        for dk in ("date", "year"):
            if t.get(dk):
                old_date = str(t[dk][0])
                break
    simple = {"title": "title", "artist": "artist", "album_artist": "albumartist", "album": "album",
              "genre": "genre", "key": "initialkey", "label": "label", "catalog_no": "catalognumber",
              "composer": "composer", "comment": "comment"}
    for k, key in simple.items():
        if k in vals:
            put(key, vals[k])
    for k, aliases in (("album_artist", ("album artist",)), ("key", ("key",)), ("label", ("organization", "publisher")),
                       ("comment", ("description",)),
                       ("catalog_no", ("catalog", "catalog #")), ("year", ("year",))):
        if k in vals:
            for a in aliases:
                if a in t:
                    del t[a]
    if "year" in vals:
        put("date", (vals.get("_date") or _swap_year(old_date, vals["year"])) if vals["year"] else "")
    if "track_no" in vals:
        put("tracknumber", str(vals["track_no"]) if vals["track_no"] else "")
        put("tracktotal", str(vals.get("track_total", 0) or "") if vals["track_no"] else "")
        if "totaltracks" in t:
            del t["totaltracks"]
    if "disc_no" in vals:
        put("discnumber", str(vals["disc_no"]) if vals["disc_no"] else "")
        put("disctotal", str(vals.get("disc_total", 0) or "") if vals["disc_no"] else "")
        if "totaldiscs" in t:
            del t["totaldiscs"]
    if "bpm" in vals:
        put("bpm", _bpm_text(vals["bpm"]) if vals["bpm"] else "")
    if "compilation" in vals:
        put("compilation", "1" if vals["compilation"] else "")
    for k, (_name, names) in _FREE.items():
        if k in vals:
            for key in [x for x in t.keys() if str(x).lower() in names]:
                del t[key]
            put({"mb_release_id": "musicbrainz_albumid", "mb_group_id": "musicbrainz_releasegroupid",
                 "barcode": "barcode"}[k], vals[k])
    if cover:
        pic = Picture()
        pic.type, pic.mime, pic.desc, pic.data = 3, _mime(cover), "", cover
        if isinstance(audio, FLAC):
            keep = [x for x in audio.pictures if x.type != 3]
            audio.clear_pictures()
            for x in keep + [pic]:
                audio.add_picture(x)
        else:
            keep = []
            for raw in t.get("metadata_block_picture") or []:
                try:
                    if Picture(base64.b64decode(raw)).type != 3:
                        keep.append(raw)
                except Exception:  # noqa: BLE001
                    keep.append(raw)
            t["metadata_block_picture"] = keep + [base64.b64encode(pic.write()).decode("ascii")]


# ---- from the library's songs -------------------------------------------------------------------------------------
def is_various(name: str) -> bool:
    return (name or "").strip().lower() in VARIOUS


def values_from_track(t, with_priority2: bool = True) -> dict:
    """What the library shows for song `t` (overrides applied), as writer values. Empty fields are
    left out (a bulk write never deletes a tag); the compilation flag only when the album artist is
    Various Artists."""
    v = {"title": t.title, "artist": t.artist, "album_artist": t.album_artist, "album": t.album,
         "genre": t.genre, "year": t.year, "track_no": t.track_number, "disc_no": t.disc_number}
    if with_priority2:
        v.update(bpm=t.bpm, key=t.key, label=t.label, catalog_no=t.catalog_no,
                 composer=getattr(t, "composer", ""), comment=getattr(t, "comment", ""))
        if is_various(t.album_artist):
            v["compilation"] = True
    return {k: x for k, x in v.items() if x not in ("", None, 0, 0.0)}


def cover_bytes(t) -> bytes | None:
    """The replacement cover of song `t` (a file in the player's app data), or None."""
    f = getattr(t, "art_file", "")
    if not f:
        return None
    try:
        return Path(f).read_bytes() or None
    except OSError:
        return None


def diff_for_track(t) -> dict:
    """{field: (file value, library value)} for the fields whose file tag differs from what the library
    shows (cover: ("", "cover") / ("cover", "new cover")). Raises TagWriteError when the file cannot be read."""
    cur = read_values(t.path)
    want = _norm(values_from_track(t))
    out = {}
    for k, v in want.items():
        if not _same(k, v, cur[k]):
            out[k] = (cur[k], v)
    cov = cover_bytes(t)
    if cov and hashlib.sha1(cov).hexdigest() != cur["cover_sha"]:
        out["cover"] = ("cover" if cur["cover_sha"] else "", "new cover")
    return out


# ---- many files at once, with a log of the old values -----------------------------------------------------------
LOG_NAME = "tag_write_log.jsonl"
COVERS_NAME = "tag_write_covers"          # old front covers (<sha1>.img), so that the undo can put them back
LOG_MAX_BYTES = 8 * 1024 * 1024           # past this the log is trimmed (see _trim_log)
LOG_MAX_AGE_DAYS = 180
COVERS_MAX_BYTES = 200 * 1024 * 1024      # cap of the side folder: the oldest covers go first
COVERS_MAX_FILES = 2000
_LOG_LOCK = threading.RLock()


class WriteResult:
    def __init__(self):
        self.written: list[str] = []
        self.unchanged: list[str] = []
        self.failed: list[tuple[str, str]] = []      # (path, reason)
        self.cancelled = False
        self.batch = ""                              # the id of this write in the log (list_batches / restore_batch)


def log_path_for(db_path: str | Path) -> Path:
    return Path(db_path).with_name(LOG_NAME)


def _log_old(log: Path, path, old: dict, batch: str = "", new: dict | None = None, **extra) -> None:
    """One JSON line per file, appended BEFORE the file is rewritten (the undo reads these). `old` / `new` hold the
    changed fields (before / what is being written) plus cover_sha; `extra`: old_date, old_cover (file name)."""
    import json
    import time

    rec = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "batch": batch, "path": str(path), "old": old, "new": new or {}}
    rec.update({k: v for k, v in extra.items() if v})
    _append(log, rec)


def _append(log: Path, rec: dict) -> None:
    import json

    line = json.dumps(rec, ensure_ascii=False)
    with _LOG_LOCK:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())


def write_files(items, log: str | Path | None = None, cancel=None, progress=None) -> WriteResult:
    """items: [(path, values, cover_bytes_or_None)]. One failure never stops the rest. `cancel()` -> True
    stops after the current file; `progress(done, total)`. The previous values of every file that is
    about to change go to `log` first (JSON lines); when the log cannot be written the file is not touched."""
    res = WriteResult()
    items = list(items)
    batch = res.batch = _new_batch_id()
    batch_covers: set[str] = set()
    if log is not None:
        _trim_log(Path(log))
    for i, (path, values, cover) in enumerate(items):
        if cancel is not None and cancel():
            res.cancelled = True
            break
        logged = False
        cur = None
        try:
            with _path_lock(Path(path)):                      # the logged values are the ones that are overwritten
                if log is not None and can_write(path):
                    try:
                        cur, raw_date, old_cov = _snapshot(Path(path), cover)
                    except TagWriteError as exc:                # no snapshot = no undo record = no write
                        raise TagWriteError(str(exc)) from exc
                    if cur is not None:
                        want = _norm({k: v for k, v in values.items() if k in FIELDS})
                        changes = [k for k, v in want.items() if not _same(k, v, cur[k])]
                        new_sha = hashlib.sha1(cover).hexdigest() if cover else ""
                        cov_change = bool(cover) and new_sha != cur["cover_sha"]
                        if changes or cov_change:
                            old = {k: cur[k] for k in changes}
                            new = {k: want[k] for k in changes}
                            if cov_change:
                                old["cover_sha"], new["cover_sha"] = cur["cover_sha"], new_sha
                            try:
                                with _LOG_LOCK:                 # a concurrent trim must not drop the cover in between
                                    saved = _save_cover(Path(log), old_cov) if cov_change and old_cov else ""
                                    if saved:
                                        batch_covers.add(saved)
                                    _log_old(Path(log), path, old, batch, new,
                                             old_date=raw_date if "year" in changes else "", old_cover=saved)
                                logged = True
                            except OSError as exc:
                                raise TagWriteError(f"the old values could not be logged ({exc.strerror or exc})") from exc
                if write_tags(path, values, cover, current=cur):
                    res.written.append(str(path))
                else:
                    res.unchanged.append(str(path))
                    if logged:
                        _mark_undone(Path(log), batch, path)
        except TagWriteError as exc:
            res.failed.append((str(path), str(exc)))
            if logged:                                  # the file was not changed: nothing to undo
                _mark_undone(Path(log), batch, path)
        if progress is not None:
            progress(i + 1, len(items))
    if log is not None:
        _prune_covers(Path(log), keep=batch_covers)
    return res


# ---- the undo ---------------------------------------------------------------------------------------------------
def _new_batch_id() -> str:
    import time

    return time.strftime("%Y%m%dT%H%M%S") + "-" + os.urandom(2).hex()


def _snapshot(p: Path, cover: bytes | None = None):
    """(canonical values, raw date tag, front cover bytes or b"" - only read when a new `cover` is coming)."""
    if not can_write(p):
        raise TagWriteError("not supported")
    ext = p.suffix.lower()
    audio = _open(p)
    cur = _canon(audio, ext)
    return cur, _raw_date(audio, ext), (_front_cover(audio, ext) if cover else b"")


def _covers_dir(log: Path) -> Path:
    return log.with_name(COVERS_NAME)


def _save_cover(log: Path, data: bytes) -> str:
    """Keep the old cover bytes (content-addressed, so the same picture is stored once). Returns the file name."""
    d = _covers_dir(log)
    d.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha1(data).hexdigest() + ".img"
    f = d / name
    if not f.exists():
        tmp = d / (name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, f)
    else:
        os.utime(f, None)                                # recently used = pruned last
    return name


def _prune_covers(log: Path, keep: set[str] | None = None) -> None:
    """Cap the side folder: at most COVERS_MAX_FILES files / COVERS_MAX_BYTES bytes, the oldest go first.
    `keep`: the covers the running batch just saved (never deleted, so one huge batch can exceed the cap)."""
    d = _covers_dir(log)
    with _LOG_LOCK:
        try:
            files = [(f.stat().st_mtime, f.stat().st_size, f) for f in d.glob("*.img")]
        except OSError:
            return
        files.sort(key=lambda x: x[0])
        total = sum(s for _m, s, _f in files)
        for _m, s, f in files:
            if len(files) <= COVERS_MAX_FILES and total <= COVERS_MAX_BYTES:
                break
            if keep and f.name in keep:
                continue
            try:
                f.unlink()
                total -= s
                files = [x for x in files if x[2] != f]
            except OSError:
                pass


def _read_log(log: Path) -> list[dict]:
    import json

    out = []
    try:
        with open(log, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue                             # a torn last line
                if isinstance(rec, dict):
                    out.append(rec)
    except OSError:
        pass
    return out


def _trim_log(log: Path) -> None:
    """Rotation: past LOG_MAX_BYTES the entries older than LOG_MAX_AGE_DAYS are dropped and then the oldest ones
    until the log is under half the cap; cover files nothing refers to any more are deleted."""
    import json
    import time

    with _LOG_LOCK:
        try:
            if log.stat().st_size <= LOG_MAX_BYTES:
                return
        except OSError:
            return
        recs = _read_log(log)
        cutoff = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - LOG_MAX_AGE_DAYS * 86400))
        recs = [r for r in recs if str(r.get("time", "")) >= cutoff]
        lines = [json.dumps(r, ensure_ascii=False) for r in recs]
        size = sum(len(x.encode("utf-8")) + 1 for x in lines)
        while lines and size > LOG_MAX_BYTES // 2:
            size -= len(lines[0].encode("utf-8")) + 1
            lines.pop(0)
            recs.pop(0)
        tmp = log.with_name(log.name + ".tmp")
        try:
            tmp.write_text("".join(x + "\n" for x in lines), encoding="utf-8")
            os.replace(tmp, log)
        except OSError:
            return
        used = {r.get("old_cover") for r in recs if r.get("old_cover")}
        try:
            for f in _covers_dir(log).glob("*.img"):
                if f.name not in used:
                    f.unlink()
        except OSError:
            pass


def _mark_undone(log: Path, batch: str, path) -> None:
    import time

    try:
        _append(log, {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "batch": batch, "path": str(path), "undone": True})
    except OSError:
        pass


class Batch:
    """One write_files call as found in the log: `entries` are the files that can still be restored."""

    def __init__(self, batch: str, time: str):
        self.batch, self.time = batch, time
        self.entries: list[dict] = []

    @property
    def files(self) -> int:
        return len({e["path"] for e in self.entries})


def list_batches(log: str | Path, limit: int = 30) -> list[Batch]:
    """Recent write batches, newest first, with the files not yet undone. Lines without a batch id (written by
    older versions, no "new" values to check against) are not restorable and are left out."""
    recs = _read_log(Path(log))
    undone = {(r.get("batch"), r.get("path")) for r in recs if r.get("undone")}
    batches: dict[str, Batch] = {}
    for r in recs:
        b = r.get("batch")
        if not b or r.get("undone") or "old" not in r or (b, r.get("path")) in undone:
            continue
        batches.setdefault(b, Batch(b, str(r.get("time", "")))).entries.append(r)
    out = sorted(batches.values(), key=lambda x: x.batch, reverse=True)
    return out[:limit]


class RestoreItem:
    def __init__(self, entry: dict):
        self.entry = entry
        self.path = entry["path"]
        self.status = "ok"                              # ok / changed / missing / unreadable
        self.reason = ""
        self.cover_note = ""                            # set when the old cover cannot be put back
        self.diff: dict = {}                            # {field: (now, after the undo)}


def plan_restore(log: str | Path, batch: Batch) -> list[RestoreItem]:
    """Check every file of `batch`: it can be restored only when its tags still equal what we wrote."""
    log = Path(log)
    items = []
    for e in batch.entries:
        it = RestoreItem(e)
        items.append(it)
        p = Path(e["path"])
        if not p.is_file():
            it.status, it.reason = "missing", "the file is gone"
            continue
        try:
            cur = read_values(p)
        except TagWriteError as exc:
            it.status, it.reason = "unreadable", str(exc)
            continue
        new, old = e.get("new") or {}, e.get("old") or {}
        for k, v in new.items():
            if k == "cover_sha":
                same = cur["cover_sha"] == v
            else:
                same = _same(k, v, cur.get(k))
            if not same:
                it.status, it.reason = "changed", "the tags were changed after moum player wrote them"
                break
        if it.status != "ok":
            continue
        for k, v in old.items():
            if k == "cover_sha":
                it.diff["cover"] = ("new cover", "old cover" if v else "")
                if v and not (log.with_name(COVERS_NAME) / str(e.get("old_cover", "x"))).is_file():
                    it.cover_note = "the old cover was not kept (the folder is capped), so the cover stays"
                    it.diff.pop("cover")
            else:
                it.diff[k] = (cur.get(k), v)
    return items


class RestoreResult:
    def __init__(self):
        self.restored: list[str] = []
        self.skipped: list[tuple[str, str]] = []         # (path, reason): changed / missing since
        self.failed: list[tuple[str, str]] = []
        self.notes: list[tuple[str, str]] = []           # restored, but with a remark (cover not restored)
        self.cancelled = False


def restore_batch(log: str | Path, batch: Batch, only: set[str] | None = None, cancel=None,
                  progress=None) -> RestoreResult:
    """Put the old values (and cover) of `batch` back. A file whose tags are not what we wrote any more, or that
    is gone, is skipped and reported. `only`: restore just these paths. The restored files are marked in the log."""
    log = Path(log)
    res = RestoreResult()
    plan = [it for it in plan_restore(log, batch) if only is None or it.path in only]
    for i, it in enumerate(reversed(plan)):             # last written, first undone
        if cancel is not None and cancel():
            res.cancelled = True
            break
        e = it.entry
        if it.status != "ok":
            res.skipped.append((it.path, it.reason))
        else:
            try:
                old = {k: v for k, v in (e.get("old") or {}).items() if k != "cover_sha"}
                cover, drop = None, False
                if "cover_sha" in (e.get("old") or {}):
                    if e["old"]["cover_sha"]:
                        f = _covers_dir(log) / str(e.get("old_cover", "x"))
                        try:
                            cover = f.read_bytes() or None
                        except OSError:
                            cover = None
                        if cover is None:
                            res.notes.append((it.path, "the old cover was not kept, so the cover stays"))
                    else:
                        drop = True                      # there was no cover before
                write_tags(it.path, old, cover=cover, drop_cover=drop, date_raw=e.get("old_date") or None)
                _mark_undone(log, str(e.get("batch", "")), it.path)
                res.restored.append(it.path)
            except TagWriteError as exc:
                res.failed.append((it.path, str(exc)))
        if progress is not None:
            progress(i + 1, len(plan))
    return res