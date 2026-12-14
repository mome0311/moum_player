"""A fake audio CD for the Import CD tests (and the screenshots): no drive, no network.

FakeCdDevice implements library/cdrom.CdDevice over generated audio; FakeBackend is what the Import CD window talks
to; FakeFetcher answers the MusicBrainz / Cover Art Archive requests from saved JSON; stub_encoder writes a real
file (soundfile) and its tags (tag_writer), like library/transcode.encode_pcm would."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import soundfile as sf

from moum_player.library import cdrom
from moum_player.library.online_lookup import OfflineError

# the example from the MusicBrainz / libdiscid documentation: 11 audio tracks
DOC_TOC = "1 11 242457 150 44942 61305 72755 96360 130485 147315 164275 190702 205412 220437"
DOC_DISC_ID = "lSOVc5h6IXSuzcamJS1Gp4_tRuA-"


def doc_toc() -> cdrom.Toc:
    v = [int(x) for x in DOC_TOC.split()]
    return cdrom.make_toc([o - 150 for o in v[3:]], v[2] - 150)


def small_toc(n: int = 3, secs: int = 4, data_last: bool = False) -> cdrom.Toc:
    """n tracks of `secs` seconds (tiny, for fast tests); optionally a data track after them."""
    starts = [i * secs * 75 for i in range(n)]
    audio = [True] * n
    leadout = n * secs * 75
    if data_last:
        starts.append(leadout + cdrom.DATA_GAP)
        audio.append(False)
        leadout = starts[-1] + 400
    return cdrom.make_toc(starts, leadout, audio)


class FakeCdDevice:
    def __init__(self, toc: cdrom.Toc, name: str = "D:", offset: int = 0, model: str = ""):
        self.name, self.toc = name, toc
        self.offset = offset                   # the drive's read offset: it delivers the audio `offset` samples late
        self.model = model
        self.calls: list[tuple[int, int]] = []
        self.fail: set[int] = set()            # sectors that always raise OSError
        self.glitch_once: set[int] = set()     # chunks starting here return wrong data on their first read
        self.on_read = None                    # callable(lba, count) - tests cancel from here
        self.ejected = False
        self.closed = False
        self._seen: set[int] = set()
        self.cdtext = None                     # a cdrom.CdText the disc "carries"
        self.cdtext_error: Exception | None = None

    @staticmethod
    def sector(lba: int) -> bytes:
        if lba < 0:
            return bytes(cdrom.SECTOR_BYTES)
        rng = np.random.default_rng(lba)
        return rng.integers(-3000, 3000, size=cdrom.SECTOR_BYTES // 2, dtype="<i2").tobytes()

    def read_toc(self):
        return self.toc

    def read_sectors(self, lba: int, count: int) -> bytes:
        self.calls.append((lba, count))
        if self.on_read:
            self.on_read(lba, count)
        if any(s in self.fail for s in range(lba, lba + count)):
            raise OSError(23, "data error")
        if self.offset:                        # raw sample j of the drive = the disc's sample j - offset
            a = lba * cdrom.SECTOR_FRAMES - self.offset
            s0 = a // cdrom.SECTOR_FRAMES
            n = -(-(a + count * cdrom.SECTOR_FRAMES) // cdrom.SECTOR_FRAMES) - s0
            stream = b"".join(self.sector(s) for s in range(s0, s0 + n))
            cut = (a - s0 * cdrom.SECTOR_FRAMES) * 4
            data = stream[cut:cut + count * cdrom.SECTOR_BYTES]
        else:
            data = b"".join(self.sector(s) for s in range(lba, lba + count))
        if lba in self.glitch_once and lba not in self._seen:
            self._seen.add(lba)
            data = b"\x01" + data[1:]
        return data

    def drive_model(self):
        return self.model

    def read_cdtext(self):
        if self.cdtext_error is not None:
            raise self.cdtext_error
        return self.cdtext

    def eject(self) -> None:
        self.ejected = True

    def close(self) -> None:
        self.closed = True


class FakeBackend:
    def __init__(self, toc: cdrom.Toc | None, drives=("D:",)):
        self.toc, self._drives = toc, list(drives)
        self.devices: list[FakeCdDevice] = []
        self.on_read = None                    # given to every device opened
        self.glitch_once: set[int] = set()
        self.cdtext = None
        self.cdtext_error: Exception | None = None
        self.offset = 0
        self.model = ""

    def supported(self) -> bool:
        return True

    def drives(self):
        return [cdrom.DriveInfo(d, d) for d in self._drives]

    def open(self, drive_id: str):
        if self.toc is None:
            raise cdrom.NoDisc("There is no disc in the drive.")
        dev = FakeCdDevice(self.toc, drive_id, self.offset, self.model)
        dev.on_read, dev.glitch_once = self.on_read, set(self.glitch_once)
        dev.cdtext, dev.cdtext_error = self.cdtext, self.cdtext_error
        self.devices.append(dev)
        return dev


def release_json(did: str, toc: cdrom.Toc, title: str = "Fake Album", artist: str = "Fake Artist", n: int = 1,
                 **extra) -> dict:
    """What musicbrainz.org/ws/2/discid/<id>?inc=artists+recordings+labels+release-groups&fmt=json returns
    (shortened to the fields moum player reads)."""
    rels = []
    for r in range(n):
        rels.append({
            "id": f"0000000{r}-aaaa-bbbb-cccc-000000000000", "title": title if n == 1 else f"{title} {r + 1}",
            "date": f"{1999 + r}-05-04", "country": "JP" if r == 0 else "GB",
            "artist-credit": [{"name": artist, "joinphrase": "", "artist": {"name": artist}}],
            "label-info": [{"catalog-number": "CAT-001", "label": {"name": "Fake Label"}}],
            "release-group": {"id": "99999999-aaaa-bbbb-cccc-000000000000", "first-release-date": "1999-05-04"},
            "cover-art-archive": {"front": True},
            "media": [{"position": 1, "track-count": len(toc.audio_tracks), "discs": [{"id": did}],
                       "tracks": [{"position": t.number, "title": f"Song {t.number}",
                                   "recording": {"id": f"rec-{t.number}", "title": f"Song {t.number}"},
                                   "artist-credit": [{"name": artist if t.number != 2 else "Guest", "joinphrase": ""}]}
                                  for t in toc.audio_tracks]}]})
    for r in rels:
        r.update(extra)                         # e.g. barcode="4943674402915", genres=[...]
    return {"id": did, "releases": rels}


COVER = None


def cover_bytes() -> bytes:
    global COVER
    if COVER is None:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QColor, QImage

        img = QImage(64, 64, QImage.Format.Format_RGB32)
        img.fill(QColor(200, 60, 60))
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "JPEG")
        COVER = bytes(ba)
    return COVER


class FakeFetcher:
    def __init__(self, payload=None, offline: bool = False, not_found: bool = False):
        self.payload, self.offline, self.not_found = payload, offline, not_found
        self.urls: list[str] = []

    def get_json(self, url, params=None):
        self.urls.append(url)
        if self.offline:
            raise OfflineError("no network")
        if self.not_found:
            raise LookupError(url)
        return json.loads(json.dumps(self.payload))

    def get_bytes(self, url):
        self.urls.append(url)
        if self.offline:
            raise OfflineError("no network")
        return cover_bytes()


def stub_encoder(frames, rate, dst, fmt, quality=None, tags=None, cover=None, cancel=None, calls=None):
    """Stands in for transcode.encode_pcm: a real file of the format, then the tags (tag_writer)."""
    from moum_player.library import tag_writer

    dst = Path(dst)
    if calls is not None:
        calls.append({"dst": dst, "fmt": fmt, "quality": quality, "tags": dict(tags or {}), "cover": cover,
                      "frames": len(frames)})
    part = dst.with_name(dst.name + ".part")
    sf_fmt = {"aiff": "AIFF", "wav": "WAV", "flac": "FLAC"}[fmt]
    sf.write(str(part), frames, rate, subtype="PCM_16", format=sf_fmt)
    if cancel is not None and cancel():
        part.unlink()
        raise RuntimeError("cancelled")
    part.replace(dst)
    if tags or cover:
        tag_writer.write_tags(dst, tags or {}, cover=cover)
    return dst


def true_frames(toc: cdrom.Toc, track: cdrom.CdTrack) -> np.ndarray:
    """What a drive with offset 0 delivers for the track (the disc's own audio)."""
    raw = b"".join(FakeCdDevice.sector(s) for s in range(track.start, track.end))
    return np.frombuffer(raw, dtype="<i2").reshape(-1, 2)


def db_bytes(toc: cdrom.Toc, confidence: int = 7, version: int = 2, entries: int = 1, skew: int = 0) -> bytes:
    """An AccurateRip dBAR file for the fake disc (what a drive with offset 0 would get); `skew` is added to the
    checksums of a second entry (a different pressing), `entries` how many."""
    from moum_player.library import accuraterip as ar

    ids = ar.disc_ids(toc)
    audio = toc.audio_tracks
    out = b""
    for e in range(entries):
        out += bytes([ids.tracks]) + ids.id1.to_bytes(4, "little") + ids.id2.to_bytes(4, "little")             + ids.cddb.to_bytes(4, "little")
        for i, t in enumerate(audio):
            fr = true_frames(toc, t)
            crc = ar.checksums(fr, i == 0, i == len(audio) - 1)[version - 1]
            c450 = ar.crc450(ar.words(fr[450 * cdrom.SECTOR_FRAMES:])) if t.sectors > 451 else 0
            add = e * skew
            out += bytes([confidence if e == 0 else 1]) + ((crc + add) & 0xFFFFFFFF).to_bytes(4, "little")                 + ((c450 + add) & 0xFFFFFFFF).to_bytes(4, "little")
    return out


class ArFetcher(FakeFetcher):
    """A fetcher for the AccurateRip tests: dBAR files by URL (`db`: bytes | LookupError | OfflineError | None = 404),
    everything else as FakeFetcher."""

    def __init__(self, db=None, payload=None, **kw):
        super().__init__(payload, **kw)
        self.db = db

    def get_data(self, url):
        self.urls.append(url)
        if isinstance(self.db, Exception):
            raise self.db
        if self.db is None:
            raise LookupError(url)
        return self.db
