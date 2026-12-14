"""Import CD: rip the chosen audio tracks of a disc into the player's library folder. No Qt (ui/cd_import_window.py
runs it on a worker thread).

For every chosen track: read the audio (cdrom.rip_track, optionally "secure"), encode it with library/transcode.py
(Settings: format, default AIFF; tags and cover are written there) straight to its place in the library folder -
the same folder layout and file naming as File > Add files (importer.relative_target) - never over an existing
file (" (2)" is added). A cancelled or failed track leaves no file behind. When the tracks are done the files are
registered as the player's own songs by the import pipeline itself (importer.run in "copy" mode: the files are
already inside the library folder, so they are only registered), and `RipResult.folders` says which folder moum
deck should learn about.
"""
from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import accuraterip, importer
from .cd_meta import ReleaseMeta
from .cdrom import RATE, CdDevice, CdError, CdTrack, NoDisc, RipCancelled, RipReport, Toc, readable_end, readable_start, rip_track
from .online_lookup import OfflineError
from .player_db import LibRow, path_key
from .tag_writer import is_various
from .tags import FileTags, read_file_tags

log = logging.getLogger(__name__)

# the file extension of each format (transcode.FORMATS keys)
EXT = {"aiff": ".aiff", "wav": ".wav", "flac": ".flac", "alac": ".m4a", "mp3": ".mp3", "aac": ".m4a"}
DEFAULT_FORMAT = "aiff"
BITRATES = (128, 192, 256, 320)
LOSSY = ("mp3", "aac")
READ_SHARE = 0.9                   # the rest of a track's progress bar is the encoding


def quality_for(fmt: str, bitrate: int | None) -> dict | None:
    return {"bitrate": int(bitrate)} if fmt in LOSSY and bitrate else None


def _encoder():
    from . import transcode

    return transcode.encode_pcm


@dataclass
class TrackJob:
    number: int                    # the track's number on the disc
    title: str = ""
    artist: str = ""


@dataclass
class TrackResult:
    number: int
    status: str = "pending"        # done | failed | cancelled
    path: str = ""
    error: str = ""
    report: RipReport = field(default_factory=RipReport)
    verdict: accuraterip.TrackVerdict | None = None      # AccurateRip's answer (None = not checked)
    crc: tuple[int, int] | None = None                    # the AccurateRip v1 and v2 checksums of what was ripped


@dataclass
class RipResult:
    tracks: list[TrackResult] = field(default_factory=list)
    run: importer.RunResult | None = None
    cancelled: bool = False
    aborted: str = ""              # the disc went away / the drive failed: why the rest was not ripped
    seconds: float = 0.0
    ar_checked: bool = False       # AccurateRip was asked for (the Verify option)
    ar_state: str = ""             # "" | ok | not_in_db | unreachable: what the database said about the disc as a whole

    @property
    def done(self) -> list[TrackResult]:
        return [t for t in self.tracks if t.status == "done"]

    @property
    def failed(self) -> list[TrackResult]:
        return [t for t in self.tracks if t.status == "failed"]

    @property
    def folders(self) -> list[str]:
        return list(self.run.folders) if self.run is not None else []

    def ar_count(self, status: str) -> int:
        return sum(1 for t in self.done if t.verdict is not None and t.verdict.status == status)

    @property
    def problems(self) -> int:
        return sum(1 for t in self.done if not t.report.clean)


def load_accuraterip(toc: Toc, fetcher=None) -> list | None:
    """The AccurateRip entries of the disc: [] = not in the database, None = they could not be had (no network, an
    odd answer, no audio track): the rip then goes on, just unverified. Never raises."""
    try:
        ids = accuraterip.disc_ids(toc)
        if fetcher is None:
            from .online_lookup import default_fetcher

            fetcher = default_fetcher()
        entries = accuraterip.fetch_db(ids, fetcher)
        alt = accuraterip.alt_disc_ids(toc)
        if not entries and alt is not None and alt != ids:          # an enhanced CD: the other FreeDB id
            entries = accuraterip.fetch_db(alt, fetcher)
        return entries
    except (OfflineError, ValueError):
        return None
    except Exception:  # noqa: BLE001 - verification is a bonus; whatever goes wrong, the rip is not touched
        log.info("AccurateRip lookup failed", exc_info=True)
        return None


def detect_read_offset(dev: CdDevice, toc: Toc, entries: list, cancelled: Callable[[], bool] | None = None,
                       max_offset: int = accuraterip.DEFAULT_RANGE) -> accuraterip.OffsetResult | None:
    """The drive's read offset from a disc that is in AccurateRip (accuraterip.detect_offset), reading a few sectors
    of some tracks. None when it cannot be found."""
    def read(first: int, count: int):
        frames, _rep = rip_track(dev, CdTrack(0, first, first + count), secure=False, cancelled=cancelled)
        return frames

    return accuraterip.detect_offset(toc, entries, read, max_offset, cancelled)


def drive_offset(settings, model: str = "") -> tuple[int, bool]:
    """(the read offset to use, whether it was ever set) for a drive: its own value (by model name) when there is
    one, else Settings' "Drive read offset"."""
    own = settings.get("cd_import_offsets") or {}
    if model and model in own:
        return int(own[model]), True
    return int(settings.get("cd_import_offset") or 0), bool(settings.get("cd_import_offset_set"))


def track_tags(rel: ReleaseMeta, job: TrackJob, total_tracks: int) -> dict:
    """The tags written into the file (tag_writer's keys); empty values are left out."""
    t = {"title": job.title.strip() or f"Track {job.number:02d}", "artist": (job.artist or rel.artist).strip(),
         "album": rel.title.strip(), "album_artist": rel.artist.strip(), "genre": rel.genre.strip(),
         "year": rel.year or 0, "track_no": job.number, "track_total": total_tracks,
         "disc_no": rel.disc_number or 1, "disc_total": rel.disc_total or 1,
         "label": rel.label.strip(), "catalog_no": rel.catalog_no.strip()}
    if rel.compilation or is_various(rel.artist):
        t["compilation"] = True                  # TCMP / cpil / COMPILATION: players group a compilation as one album
    if rel.source == "musicbrainz":              # so that a later "look up album info" finds exactly this release
        t.update(mb_release_id=rel.mbid, mb_group_id=rel.group_mbid, barcode=rel.barcode)
    return {k: v for k, v in t.items() if v not in ("", 0, None, False)}


def _file_tags(tags: dict, seconds: float, ext: str) -> FileTags:
    return FileTags(title=tags.get("title", ""), artist=tags.get("artist", ""), album=tags.get("album", ""),
                    album_artist=tags.get("album_artist", ""), genre=tags.get("genre", ""), year=tags.get("year"),
                    track_number=tags.get("track_no"), disc_number=tags.get("disc_no"), label=tags.get("label", ""),
                    catalog_no=tags.get("catalog_no", ""), duration=seconds, file_format=ext.lstrip("."))


def free_name(target: str, taken: set[str]) -> str:
    """`target`, or "name (2).ext", "name (3).ext" ... - the first name that is neither a file nor already used."""
    base, ext = os.path.splitext(target)
    cand, n = target, 1
    while os.path.exists(cand) or path_key(cand) in taken:
        n += 1
        cand = f"{base} ({n}){ext}"
    return cand


def _cleanup(dst: str, root: str) -> None:
    """Remove a partial `dst` (we created it) and the folders made for it when they are empty again."""
    for p in (dst, dst + importer.PART_SUFFIX):
        try:
            os.remove(p)
        except OSError:
            pass
    d = os.path.dirname(dst)
    root_k = path_key(root)
    while d and path_key(d) != root_k and path_key(d).startswith(root_k):
        try:
            os.rmdir(d)
        except OSError:
            break
        d = os.path.dirname(d)


def rip_disc(dev: CdDevice, toc: Toc, rel: ReleaseMeta, jobs: list[TrackJob], dest_root: str | Path,
             fmt: str = DEFAULT_FORMAT, quality: dict | None = None, secure: bool = True,
             layout: str = importer.DEFAULT_LAYOUT, cover: bytes | None = None,
             on_rows: Callable[[list[LibRow], dict], None] | None = None,
             progress: Callable[[int, int, float], None] | None = None,
             cancel: Callable[[], bool] | None = None, encoder=None, chunk: int | None = None,
             offset: int = 0, verify: bool = False, ar_entries: list | None = None,
             offset_known: bool = True) -> RipResult:
    """Rip `jobs` (the chosen audio tracks, with their edited titles). `progress(i, n, frac)`: track i (0-based) of n
    is `frac` done. Data tracks are never ripped (jobs for them end as failed).

    `offset`: the drive's read offset in samples (cdrom.rip_track). `verify`: check every ripped track against
    AccurateRip; `ar_entries`: the database's entries for the disc (accuraterip.fetch_db), [] = not in the database,
    None = it could not be asked (then the tracks are "unverified"); `offset_known`: False when the offset was never
    set (a mismatch then says so instead of "mismatch")."""
    t0 = time.perf_counter()
    cancel = cancel or (lambda: False)
    progress = progress or (lambda *_a: None)
    encoder = encoder or _encoder()
    ext = EXT.get(fmt, "." + fmt)
    dest_root = os.path.abspath(str(dest_root))
    by_num = {t.number: t for t in toc.tracks}
    total_cd = len(toc.audio_tracks)
    res = RipResult(ar_checked=verify)
    if verify:
        res.ar_state = "unreachable" if ar_entries is None else ("ok" if ar_entries else "not_in_db")
    audio_pos = {t.number: i for i, t in enumerate(toc.audio_tracks)}
    taken: set[str] = set()
    items: list[importer.Item] = []

    # the names first: the album's artists / discs decide "Various Artists" like in an import
    prepared = []
    for job in jobs:
        tags = track_tags(rel, job, total_cd)
        tr_ = by_num.get(job.number)
        secs = tr_.seconds if tr_ is not None else 0.0
        it = importer.Item(path="track" + ext, key="", tags=_file_tags(tags, secs, ext))
        prepared.append((job, tags, it))
    groups = importer._album_groups([p[2] for p in prepared], True)

    n = len(prepared)
    for i, (job, tags, it) in enumerate(prepared):
        tr_ = by_num.get(job.number)
        out = TrackResult(job.number)
        res.tracks.append(out)
        if tr_ is None or not tr_.audio:
            out.status, out.error = "failed", "This is not an audio track."
            continue
        if cancel():
            out.status = "cancelled"
            res.cancelled = True
            continue
        progress(i, n, 0.0)
        dst = free_name(os.path.join(dest_root, importer.relative_target(it, layout, groups, True)), taken)
        taken.add(path_key(dst))
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            kw = {"chunk": chunk} if chunk else {}
            frames, out.report = rip_track(dev, tr_, secure, lambda d, t, i=i: progress(i, n, READ_SHARE * d / max(1, t)),
                                           cancel, offset=offset, limit=(readable_start(toc, tr_), readable_end(toc, tr_)), **kw)
            progress(i, n, READ_SHARE)
            if verify:
                pos = audio_pos[tr_.number]
                out.crc = accuraterip.checksums(frames, pos == 0, pos == len(audio_pos) - 1)
                out.verdict = accuraterip.verify_track(ar_entries, pos, out.crc[0], out.crc[1], offset_known)
            encoder(frames, RATE, Path(dst), fmt, quality=quality, tags=tags, cover=cover, cancel=cancel)
        except RipCancelled:
            out.status = "cancelled"
            res.cancelled = True
            _cleanup(dst, dest_root)
            continue
        except NoDisc as exc:
            out.status, out.error = "failed", str(exc)
            res.aborted = str(exc)
            _cleanup(dst, dest_root)
            break
        except Exception as exc:  # noqa: BLE001 - one bad track must not stop the others
            _cleanup(dst, dest_root)
            if cancel():
                out.status = "cancelled"
                res.cancelled = True
                continue
            out.status, out.error = "failed", str(exc) or exc.__class__.__name__
            if isinstance(exc, CdError):
                res.aborted = str(exc)
                break
            continue
        if cancel() and not os.path.isfile(dst):         # an encoder that stopped quietly
            out.status = "cancelled"
            res.cancelled = True
            _cleanup(dst, dest_root)
            continue
        out.status, out.path = "done", dst
        progress(i, n, 1.0)
        ft = read_file_tags(dst)
        if ft.error:                                      # unreadable here: what we wrote is the best we know
            ft = it.tags
        else:
            ft.duration = ft.duration or it.tags.duration
        items.append(importer.Item(path=dst, key=path_key(dst), tags=ft))
    if items:
        scan_res = importer.ScanResult(items=items)
        res.run = importer.run(scan_res, "copy", dest_root, layout, "import", False, on_rows=on_rows)
    res.seconds = time.perf_counter() - t0
    return res
