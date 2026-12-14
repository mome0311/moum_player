"""Audio CD access for "Import CD" (ripping your own discs). Windows only, pure ctypes - no new dependency.

Windows: the optical drives (GetLogicalDrives + GetDriveTypeW == DRIVE_CDROM), the drive opened as `\\\\.\\X:`
(CreateFileW), the table of contents (IOCTL_CDROM_READ_TOC), raw audio sectors (IOCTL_CDROM_RAW_READ, 2352
bytes per sector, track mode CDDA, a few dozen sectors per call) and eject (IOCTL_STORAGE_EJECT_MEDIA).
Nothing here touches copy protection: a disc that cannot be read plainly is reported as unreadable.

Everything above the device is Qt-free and works on a small `CdDevice` protocol, so the tests (and the
screenshots) use a fake device and never a real drive:

    read_toc() -> Toc   read_sectors(lba, count) -> bytes   eject()   close()

`rip_track()` reads one audio track (data tracks are never offered: `Toc.audio_tracks`). Each chunk is retried;
"secure" mode reads every chunk twice and reads again until two reads agree. A sector that stays unreadable is
filled with silence and reported (the rip goes on). `cancelled()` is polled between chunks.
"""
from __future__ import annotations

import ctypes
import string
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

SECTOR_BYTES = 2352                 # one raw audio sector: 588 stereo frames of 16-bit PCM
SECTOR_FRAMES = SECTOR_BYTES // 4
RATE = 44100
CHUNK_SECTORS = 24                  # IOCTL_CDROM_RAW_READ is limited to 64 KiB per call (<= 26 sectors)
MAX_CHUNK_SECTORS = 26
PREGAP = 150                        # TOC addresses count from the start of the disc: LBA = address - 150
DATA_GAP = 11400                    # audio -> data track on an enhanced CD (MusicBrainz / libdiscid rule)
LEADOUT = 0xAA
UNSUPPORTED = "CD import is available on Windows only."

IS_WINDOWS = sys.platform == "win32"


class CdError(Exception):
    """The drive or the disc cannot be used (message is shown to the user)."""


class NoDisc(CdError):
    """No disc in the drive (or it is not ready / not an audio disc)."""


class RipCancelled(Exception):
    pass


# ---- the table of contents --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class CdTrack:
    number: int
    start: int                # first sector (LBA: the disc's first audio sector is 0)
    end: int                  # one past the last sector
    audio: bool = True

    @property
    def sectors(self) -> int:
        return max(0, self.end - self.start)

    @property
    def seconds(self) -> float:
        return self.sectors / 75.0


@dataclass
class Toc:
    tracks: list[CdTrack] = field(default_factory=list)   # every track in the session, data ones included
    leadout: int = 0                                       # LBA of the lead-out

    @property
    def audio_tracks(self) -> list[CdTrack]:
        return [t for t in self.tracks if t.audio]

    @property
    def data_tracks(self) -> list[CdTrack]:
        return [t for t in self.tracks if not t.audio]

    @property
    def first(self) -> int:
        return self.tracks[0].number if self.tracks else 0

    @property
    def last(self) -> int:
        return self.tracks[-1].number if self.tracks else 0


def make_toc(starts: list[int], leadout: int, audio: list[bool] | None = None, first: int = 1) -> Toc:
    """A Toc from the start sectors (LBA) of tracks first..first+n-1 and the lead-out. An audio track right before a
    data track ends DATA_GAP sectors before it (the gap an enhanced CD keeps between its sessions)."""
    audio = audio if audio is not None else [True] * len(starts)
    tracks = []
    for i, st in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else leadout
        if audio[i] and i + 1 < len(starts) and not audio[i + 1] and end - st > DATA_GAP:
            end -= DATA_GAP
        tracks.append(CdTrack(first + i, st, end, bool(audio[i])))
    return Toc(tracks, leadout)


def parse_toc(buf: bytes) -> Toc:
    """The CDROM_TOC structure: Length (big endian, 2) | FirstTrack | LastTrack | TRACK_DATA[]: Reserved | Control/Adr
    | TrackNumber | Reserved | Address[4] (Address[1..3] = minute, second, frame; the lead-out is track 0xAA)."""
    if len(buf) < 4:
        raise CdError("The disc's table of contents could not be read.")
    length = int.from_bytes(buf[0:2], "big")
    first, last = buf[2], buf[3]
    entries = max(0, (min(length + 2, len(buf)) - 4) // 8)
    starts, audio, nums = [], [], []
    leadout = None
    for i in range(entries):
        e = buf[4 + i * 8: 12 + i * 8]
        control, number = e[1] & 0x0F, e[2]     # Adr = high nibble, Control = low (0x10 audio, 0x14 data)
        m, s, f = e[5], e[6], e[7]
        lba = (m * 60 + s) * 75 + f - PREGAP
        if number == LEADOUT:
            leadout = lba
        elif first <= number <= last:
            starts.append(lba)
            audio.append(not (control & 0x04))
            nums.append(number)
    if leadout is None or not starts:
        raise CdError("The disc's table of contents could not be read.")
    return make_toc(starts, leadout, audio, nums[0])


# ---- CD-Text ------------------------------------------------------------------------------------------------------
PACK_BYTES = 18                     # type | track (+ extension flag) | sequence | block / char position | 12 text | CRC 2
PACK_TITLE, PACK_PERFORMER, PACK_SIZE_INFO = 0x80, 0x81, 0x8F
CHARSET_MSJIS = 0x80                # first byte of the block's size-information pack: 0 = ISO 8859-1, 1 = ASCII


@dataclass
class CdText:
    """What the disc itself says (CD-Text, first block): the album's and each track's title / performer."""
    album: str = ""
    album_artist: str = ""
    titles: dict[int, str] = field(default_factory=dict)       # track number -> title
    artists: dict[int, str] = field(default_factory=dict)      # track number -> performer

    def empty(self) -> bool:
        return not (self.album or self.album_artist or any(self.titles.values()) or any(self.artists.values()))


def _split_strings(stream: bytes, msjis: bool, double: bool) -> list[bytes]:
    """The NUL-terminated strings of a pack-type stream. A double byte block (the packs' DBCC bit) ends a string with
    two NULs. In MS-JIS a lead byte takes the next byte with it, so a trail byte is never taken for a terminator."""
    out, cur, i = [], bytearray(), 0
    while i < len(stream):
        b = stream[i]
        if b == 0:
            out.append(bytes(cur))
            cur = bytearray()
            i += 2 if double and stream[i + 1:i + 2] == b"\x00" else 1
        elif msjis and (0x81 <= b <= 0x9F or 0xE0 <= b <= 0xFC) and i + 1 < len(stream):
            cur += stream[i:i + 2]
            i += 2
        else:
            cur.append(b)
            i += 1
    if cur:
        out.append(bytes(cur))             # the last string had no terminator (cut-off data)
    return out


def _decode_text(raw: bytes, charset: int) -> str:
    codec = "cp932" if charset == CHARSET_MSJIS else "latin-1"
    return raw.decode(codec, errors="replace").strip("\x00").strip()


def parse_cdtext(packs: bytes) -> CdText | None:
    """The CD-Text of 18-byte packs (no header). Only the first block (lowest block number) is read: pack types 0x80
    (title) and 0x81 (performer); track 0 is the album. A string can run over several packs (the stream of a pack
    type is cut at the NULs); a lone TAB means "same as the previous track". The CRC is not checked (a bad pack still
    carries its text). None when the disc has no text."""
    parsed = []
    for off in range(0, len(packs) - PACK_BYTES + 1, PACK_BYTES):
        p = packs[off:off + PACK_BYTES]
        if 0x80 <= p[0] <= 0x8F:
            parsed.append({"type": p[0], "track": p[1] & 0x7F, "seq": p[2], "block": (p[3] >> 4) & 0x07,
                           "dbcc": bool(p[3] & 0x80), "text": bytes(p[4:16])})
    if not parsed:
        return None
    block = min(x["block"] for x in parsed)
    first = sorted((x for x in parsed if x["block"] == block), key=lambda x: x["seq"])
    size_info = next((x for x in first if x["type"] == PACK_SIZE_INFO), None)
    charset = size_info["text"][0] if size_info is not None else 0
    out = CdText()
    for ptype, target in ((PACK_TITLE, out.titles), (PACK_PERFORMER, out.artists)):
        items = [x for x in first if x["type"] == ptype]
        if not items:
            continue
        strings = _split_strings(b"".join(x["text"] for x in items), charset == CHARSET_MSJIS, items[0]["dbcc"])
        prev = ""
        for k, raw in enumerate(strings):
            n = items[0]["track"] + k
            txt = prev if raw in (b"\t", b"\t\t") else _decode_text(raw, charset)         # a lone TAB: same as the previous one
            if n == 0:
                if ptype == PACK_TITLE:
                    out.album = txt
                else:
                    out.album_artist = txt
            elif txt:
                target[n] = txt
            prev = txt
    return None if out.empty() else out


def parse_cdtext_toc(buf: bytes) -> CdText | None:
    """The answer of IOCTL_CDROM_READ_TOC_EX (CDTEXT): Length (big endian, 2) | 2 reserved | packs."""
    if len(buf) < 4:
        return None
    length = int.from_bytes(buf[0:2], "big")
    return parse_cdtext(buf[4:min(len(buf), length + 2)])


# ---- the device ---------------------------------------------------------------------------------------------------
class CdDevice(Protocol):
    name: str

    def read_toc(self) -> Toc: ...

    def read_sectors(self, lba: int, count: int) -> bytes: ...

    def eject(self) -> None: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class DriveInfo:
    id: str                   # "D:" - what open_drive() takes
    label: str                # what the picker shows


def is_supported() -> bool:
    return IS_WINDOWS


# IOCTL codes (winioctl.h / ntddcdrm.h)
IOCTL_CDROM_READ_TOC = 0x00024000
IOCTL_CDROM_RAW_READ = 0x0002403E
IOCTL_CDROM_READ_TOC_EX = 0x00024054
CDROM_READ_TOC_EX_FORMAT_CDTEXT = 0x05
IOCTL_STORAGE_EJECT_MEDIA = 0x002D4808
IOCTL_STORAGE_QUERY_PROPERTY = 0x002D1400
TRACK_MODE_CDDA = 2
DRIVE_CDROM = 5
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ, FILE_SHARE_WRITE = 1, 2
OPEN_EXISTING = 3
ERRORS_NO_DISC = {21, 1112, 1110, 1785, 4303, 4318}      # not ready, no media, unrecognised media ...


def parse_storage_descriptor(buf: bytes) -> str:
    """STORAGE_DEVICE_DESCRIPTOR: Version, Size (4 each) | DeviceType, Modifier, Removable, Queueing (1 each) |
    VendorIdOffset, ProductIdOffset, ProductRevisionOffset, SerialNumberOffset (4 each) ... Each offset points at a
    NUL-terminated ASCII string inside the buffer (0 = none). -> "VENDOR PRODUCT"."""
    if len(buf) < 20:
        return ""

    def text(off: int) -> str:
        if off <= 0 or off >= len(buf):
            return ""
        end = buf.find(b"\x00", off)
        return buf[off:len(buf) if end < 0 else end].decode("ascii", "ignore").strip()

    vendor = int.from_bytes(buf[12:16], "little")
    product = int.from_bytes(buf[16:20], "little")
    return " ".join(x for x in (text(vendor), text(product)) if x)


class _RawReadInfo(ctypes.Structure):
    _fields_ = [("DiskOffset", ctypes.c_longlong), ("SectorCount", ctypes.c_ulong), ("TrackMode", ctypes.c_ulong)]


def _kernel32():
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                              wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE
    k.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                  wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k.DeviceIoControl.restype = wintypes.BOOL
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CloseHandle.restype = wintypes.BOOL
    k.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    k.GetDriveTypeW.restype = wintypes.UINT
    k.GetLogicalDrives.restype = wintypes.DWORD
    return k


def list_drives() -> list[DriveInfo]:
    """The optical drives (empty off Windows). Opens nothing."""
    if not IS_WINDOWS:
        return []
    k = _kernel32()
    mask = k.GetLogicalDrives()
    out = []
    for i, letter in enumerate(string.ascii_uppercase):
        if mask & (1 << i) and k.GetDriveTypeW(f"{letter}:\\") == DRIVE_CDROM:
            out.append(DriveInfo(f"{letter}:", f"{letter}:"))
    return out


class WindowsCdDevice:
    """A drive opened as \\\\.\\X: (read only)."""

    def __init__(self, drive: str):
        if not IS_WINDOWS:
            raise CdError(UNSUPPORTED)
        self.name = drive.rstrip("\\")[:2].upper()
        self._k = _kernel32()
        self._invalid = ctypes.c_void_p(-1).value
        h = self._k.CreateFileW(f"\\\\.\\{self.name}", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, None,
                                OPEN_EXISTING, 0, None)
        if h is None or h == self._invalid:
            err = ctypes.get_last_error()
            if err in ERRORS_NO_DISC:
                raise NoDisc("There is no disc in the drive.")
            raise CdError("The drive could not be opened.")
        self._h = h

    def _ioctl(self, code: int, inp, out) -> int:
        from ctypes import wintypes

        got = wintypes.DWORD(0)
        ok = self._k.DeviceIoControl(self._h, code, ctypes.byref(inp) if inp is not None else None,
                                     ctypes.sizeof(inp) if inp is not None else 0, ctypes.byref(out),
                                     ctypes.sizeof(out), ctypes.byref(got), None)
        if not ok:
            err = ctypes.get_last_error()
            if err in ERRORS_NO_DISC:
                raise NoDisc("There is no readable disc in the drive.")
            raise OSError(err, f"DeviceIoControl failed ({err})")
        return int(got.value)

    def read_toc(self) -> Toc:
        buf = ctypes.create_string_buffer(804)
        n = self._ioctl(IOCTL_CDROM_READ_TOC, None, buf)
        return parse_toc(buf.raw[:n])

    def read_cdtext(self) -> CdText | None:
        """The disc's CD-Text, or None: no text on the disc, an old drive, any error (never raised)."""
        for size in (0x8000, 0x1000):
            buf = ctypes.create_string_buffer(size)
            req = ctypes.create_string_buffer(bytes([CDROM_READ_TOC_EX_FORMAT_CDTEXT, 0, 0, 0]), 4)
            try:
                n = self._ioctl(IOCTL_CDROM_READ_TOC_EX, req, buf)
            except (OSError, CdError):
                continue
            try:
                return parse_cdtext_toc(buf.raw[:n])
            except Exception:  # noqa: BLE001 - odd data from a drive is "no CD-Text"
                return None
        return None

    def read_sectors(self, lba: int, count: int) -> bytes:
        count = max(1, min(count, MAX_CHUNK_SECTORS))
        info = _RawReadInfo(lba * 2048, count, TRACK_MODE_CDDA)      # DiskOffset is in 2048-byte units
        buf = ctypes.create_string_buffer(count * SECTOR_BYTES)
        n = self._ioctl(IOCTL_CDROM_RAW_READ, info, buf)
        if n < count * SECTOR_BYTES:
            raise OSError(0, "short read")
        return buf.raw

    def drive_model(self) -> str:
        """"VENDOR PRODUCT" of the drive (IOCTL_STORAGE_QUERY_PROPERTY, device descriptor; the serial number is not
        read), or "" when it cannot be had. Never raised."""
        try:
            query = ctypes.create_string_buffer(12)               # PropertyId 0 (device), QueryType 0 (standard)
            buf = ctypes.create_string_buffer(1024)
            n = self._ioctl(IOCTL_STORAGE_QUERY_PROPERTY, query, buf)
            return parse_storage_descriptor(buf.raw[:n])
        except Exception:  # noqa: BLE001 - the model is a convenience only
            return ""

    def eject(self) -> None:
        # eject needs read access only; reopen after closing the reading handle
        self.close()
        k = self._k
        h = k.CreateFileW(f"\\\\.\\{self.name}", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                          None, OPEN_EXISTING, 0, None)
        if h is None or h == self._invalid:
            raise CdError("The drive could not be opened to eject the disc.")
        try:
            from ctypes import wintypes

            got = wintypes.DWORD(0)
            if not k.DeviceIoControl(h, IOCTL_STORAGE_EJECT_MEDIA, None, 0, None, 0, ctypes.byref(got), None):
                raise CdError("The disc could not be ejected.")
        finally:
            k.CloseHandle(h)

    def close(self) -> None:
        h, self._h = getattr(self, "_h", None), None
        if h:
            self._k.CloseHandle(h)


def open_drive(drive_id: str) -> CdDevice:
    return WindowsCdDevice(drive_id)


class SystemBackend:
    """What the Import CD window talks to: the drives and a way to open one (tests give it a fake one)."""

    def supported(self) -> bool:
        return is_supported()

    def drives(self) -> list[DriveInfo]:
        return list_drives()

    def open(self, drive_id: str) -> CdDevice:
        return open_drive(drive_id)


# ---- ripping ------------------------------------------------------------------------------------------------------
@dataclass
class RipReport:
    """How a track's read went. `unreadable`: sectors (LBA) that stayed unreadable (silence was used);
    `rereads`: chunks read again because two reads differed (secure mode) or one failed;
    `unverified`: chunks where secure mode never got two equal reads."""
    unreadable: list[int] = field(default_factory=list)
    rereads: int = 0
    unverified: int = 0

    @property
    def clean(self) -> bool:
        return not self.unreadable and not self.unverified

    def merge(self, other: RipReport) -> None:
        self.unreadable += other.unreadable
        self.rereads += other.rereads
        self.unverified += other.unverified


def _read_chunk(dev: CdDevice, lba: int, count: int, retries: int, report: RipReport) -> bytes | None:
    for attempt in range(retries + 1):
        try:
            data = dev.read_sectors(lba, count)
            if len(data) == count * SECTOR_BYTES:
                return data
        except NoDisc:
            raise
        except OSError:
            pass
        if attempt < retries:
            report.rereads += 1
    return None


def _read_verified(dev: CdDevice, lba: int, count: int, retries: int, report: RipReport) -> bytes | None:
    """Secure mode: two reads that agree. After `retries` extra rounds without agreement the last read is used
    and the chunk is counted as unverified."""
    prev = _read_chunk(dev, lba, count, retries, report)
    if prev is None:
        return None
    for _ in range(retries + 1):
        cur = _read_chunk(dev, lba, count, retries, report)
        if cur is None:
            return None
        if cur == prev:
            return cur
        report.rereads += 1
        prev = cur
    report.unverified += 1
    return prev


def readable_end(toc: Toc | None, track: CdTrack) -> int | None:
    """One past the last sector that may be read for `track` when its audio is shifted later (a positive read offset):
    the next track's audio is fine, the lead-out and a data track's gap are not. None = no toc, no limit known."""
    if toc is None:
        return None
    nxt = next((t for t in toc.tracks if t.number == track.number + 1), None)
    if nxt is not None and nxt.audio:
        return min(toc.leadout, nxt.end)
    return track.end


def readable_start(toc: Toc | None, track: CdTrack) -> int:
    """The first sector that may be read for `track` when its audio is shifted earlier (a negative read offset): a
    data track right before it (a mixed-mode disc) is not audio, so the track's own start is the limit then."""
    if toc is None:
        return 0
    prev = next((t for t in toc.tracks if t.number == track.number - 1), None)
    return track.start if prev is not None and not prev.audio else 0


def rip_track(dev: CdDevice, track: CdTrack, secure: bool = True, progress: Callable[[int, int], None] | None = None,
              cancelled: Callable[[], bool] | None = None, chunk: int = CHUNK_SECTORS,
              retries: int = 3, offset: int = 0, limit: tuple[int, int | None] = (0, None)) -> tuple[np.ndarray, RipReport]:
    """The track's audio as int16 frames (n, 2) at 44.1 kHz, and how the read went. Raises RipCancelled.

    `offset`: the drive's read offset in samples (AccurateRip's convention: a drive with offset +N delivers the audio
    N samples late, so the track starts N samples into what the drive reads at the track's first sector). The track's
    samples are taken from [start * 588 + offset, end * 588 + offset): the extra sectors at either edge are read as
    well; where the disc has none (before sector `limit[0]`, from sector `limit[1]` on - the lead-in / lead-out) the
    track gets silence. With offset 0 exactly the track's own sectors are read, as before."""
    chunk = max(1, min(int(chunk), MAX_CHUNK_SECTORS))
    report = RipReport()
    a = track.start * SECTOR_FRAMES + int(offset)
    b = track.end * SECTOR_FRAMES + int(offset)
    first = a // SECTOR_FRAMES                                    # the sectors that hold those samples
    stop = -(-b // SECTOR_FRAMES)
    lo = min(max(first, limit[0]), stop)
    hi = max(lo, stop if limit[1] is None else min(stop, limit[1]))
    total = max(1, hi - lo) if track.sectors else 0
    raw = bytearray()
    lba = lo
    while lba < hi:
        if cancelled is not None and cancelled():
            raise RipCancelled()
        n = min(chunk, hi - lba)
        data = (_read_verified if secure else _read_chunk)(dev, lba, n, retries, report)
        if data is None:                       # the chunk would not read: sector by sector, silence for the bad ones
            pieces = []
            for s in range(lba, lba + n):
                if cancelled is not None and cancelled():
                    raise RipCancelled()
                one = _read_chunk(dev, s, 1, retries, report)
                if one is None:
                    report.unreadable.append(s)
                    one = bytes(SECTOR_BYTES)
                pieces.append(one)
            data = b"".join(pieces)
        raw += data
        lba += n
        if progress is not None:
            progress(lba - lo, total)
    if lo != first or hi != stop:             # lead-in / lead-out: silence where the disc has no sectors
        raw = bytearray((lo - first) * SECTOR_BYTES) + raw + bytearray((stop - hi) * SECTOR_BYTES)
    frames = np.frombuffer(raw, dtype="<i2").reshape(-1, 2)
    if a != first * SECTOR_FRAMES or b != stop * SECTOR_FRAMES:
        skip = a - first * SECTOR_FRAMES
        frames = frames[skip:skip + (b - a)]
    return frames, report

