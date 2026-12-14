"""The one encoder: raw audio or an audio file -> aiff / wav / flac / alac / mp3 / aac, with tags and cover.

Used by Convert (Edit > Convert...) and by CD import. Public API (do not rename):

    FORMATS, FormatInfo, available_formats(), encode_pcm(...), encode_file(...), TranscodeError

aiff / wav / flac (and mp3, where libsndfile has it) are written with soundfile; alac / aac (and mp3
without libsndfile support, or at a sample rate MPEG audio cannot do) go through ffmpeg - the app's usual
lookup (audio.sources.find_ffmpeg). Sources that need ffmpeg to be read (m4a / alac / aac) go through it too.

Every file is written to a temp name next to the destination (`.<name>.moum-conv.<ext>`), tagged there, and
only then renamed over the destination (os.replace): a failed or cancelled run never leaves a partial
destination file, and the temp file is always removed. An existing destination is replaced - callers that
must not overwrite check first.

`quality` is a dict: {"bit_depth": 16 | 24} for aiff / wav / flac / alac (missing = the source's depth, 16 for
CD audio), {"bitrate": kbps} for mp3 / aac (BITRATE_V0 = 0 means mp3 VBR V0). `tags` is a tag_writer values dict
(title, artist, album, album_artist, genre, year, track_no, track_total, disc_no, disc_total, bpm, key, label,
catalog_no, compilation).
"""
from __future__ import annotations

import glob
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf

BITRATE_V0 = 0                      # mp3 only: variable bit rate, quality 0 (about 245 kbps)
_BLOCK = 65536                      # frames per read / write
_FFMPEG_SOURCES = {".m4a", ".alac", ".aac", ".mp4"}
_MP3_RATES = {8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000}


class TranscodeError(Exception):
    """A conversion that could not be done; the message is fit to show to the user."""


class TranscodeCancelled(TranscodeError):
    """The cancel callback said stop; nothing was written."""


@dataclass(frozen=True)
class FormatInfo:
    key: str
    label: str
    ext: str
    lossless: bool
    needs_ffmpeg: bool
    bit_depths: tuple = ()                       # offered bit depths (PCM / FLAC / ALAC)
    bitrates: tuple = ()                         # offered kbps (mp3 / aac); BITRATE_V0 = VBR V0
    default_quality: dict = field(default_factory=dict)


def _mp3_native() -> bool:
    try:
        return "MP3" in sf.available_formats()
    except Exception:  # noqa: BLE001
        return False


FORMATS: dict[str, FormatInfo] = {
    "aiff": FormatInfo("aiff", "AIFF", ".aiff", True, False, (16, 24), (), {"bit_depth": 16}),
    "wav": FormatInfo("wav", "WAV", ".wav", True, False, (16, 24), (), {"bit_depth": 16}),
    "flac": FormatInfo("flac", "FLAC", ".flac", True, False, (16, 24), (), {"bit_depth": 16}),
    "alac": FormatInfo("alac", "ALAC (Apple Lossless)", ".m4a", True, True, (16, 24), (), {"bit_depth": 16}),
    # mp3 is written by libsndfile when it has MPEG support (1.1+); ffmpeg is only a fallback
    "mp3": FormatInfo("mp3", "MP3", ".mp3", False, not _mp3_native(), (), (128, 192, 256, 320, BITRATE_V0),
                      {"bitrate": 320}),
    "aac": FormatInfo("aac", "AAC (m4a)", ".m4a", False, True, (), (128, 192, 256, 320), {"bitrate": 256}),
}


def find_ffmpeg() -> str | None:
    from ..audio.sources import find_ffmpeg as _find

    return _find()


def ffmpeg_path_arg(path) -> str:
    from ..audio.sources import ffmpeg_path_arg as _arg

    return _arg(path)


def available_formats() -> list[str]:
    """The format keys that can be written on this machine (ffmpeg-only formats need ffmpeg)."""
    have = find_ffmpeg() is not None
    return [k for k, f in FORMATS.items() if have or not f.needs_ffmpeg]


def bitrate_label(v: int) -> str:
    return "V0 (VBR)" if v == BITRATE_V0 else f"{v} kbps"


def format_for_path(path: str | Path) -> str | None:
    """The FORMATS key a file's extension says ('.m4a' is ambiguous: alac / aac are not told apart here)."""
    ext = Path(path).suffix.lower()
    if ext == ".aif":
        ext = ".aiff"
    for k, f in FORMATS.items():
        if f.ext == ext:
            return k
    return None


def target_path(src: str | Path, fmt: str) -> Path:
    """`src` with the extension of `fmt` (same folder, same name)."""
    return Path(src).with_suffix(_info(fmt).ext)


def _info(fmt: str) -> FormatInfo:
    try:
        return FORMATS[fmt]
    except KeyError:
        raise TranscodeError(f"Unknown format: {fmt}") from None


def _check_available(info: FormatInfo) -> None:
    if info.needs_ffmpeg and find_ffmpeg() is None:
        raise TranscodeError(f"{info.label} needs ffmpeg, which was not found. "
                             "Install it in Settings > Library, or choose another format.")


# ---- quality ---------------------------------------------------------------------------------------------------
def _depth(info: FormatInfo, quality: dict | None, hint: int) -> int:
    d = (quality or {}).get("bit_depth")
    if d in info.bit_depths:
        return int(d)
    return 24 if hint > 16 and 24 in info.bit_depths else 16


def _bitrate(info: FormatInfo, quality: dict | None) -> int:
    b = (quality or {}).get("bitrate")
    if b in info.bitrates:
        return int(b)
    return int(info.default_quality.get("bitrate", 256))


def _sf_params(info: FormatInfo, quality: dict | None, hint: int) -> dict:
    if info.key == "mp3":
        b = _bitrate(info, quality)
        if b == BITRATE_V0:
            return {"format": "MP3", "subtype": "MPEG_LAYER_III", "bitrate_mode": "VARIABLE", "compression_level": 0.0}
        # libsndfile: compression 0.0 = about 320 kbps, 0.5 = about 160 (measured)
        return {"format": "MP3", "subtype": "MPEG_LAYER_III", "bitrate_mode": "CONSTANT",
                "compression_level": min(0.99, max(0.0, 1.0 - b / 320.0))}
    return {"format": info.key.upper(), "subtype": f"PCM_{_depth(info, quality, hint)}"}


def _subtype_depth(subtype: str) -> int:
    s = subtype.upper()
    if any(x in s for x in ("24", "32", "FLOAT", "DOUBLE", "64")):
        return 24
    return 16


# ---- ffmpeg ----------------------------------------------------------------------------------------------------
def _flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def _ffmpeg_out_args(info: FormatInfo, quality: dict | None, rate: int, hint: int) -> list[str]:
    k = info.key
    if k in ("aiff", "wav"):
        d = _depth(info, quality, hint)
        return ["-c:a", f"pcm_s{d}{'be' if k == 'aiff' else 'le'}", "-f", k]
    if k == "flac":
        d = _depth(info, quality, hint)
        return ["-c:a", "flac", "-sample_fmt", "s16" if d == 16 else "s32", "-f", "flac"] + \
               ([] if d == 16 else ["-bits_per_raw_sample", "24"])
    if k == "alac":
        d = _depth(info, quality, hint)
        return ["-c:a", "alac", "-sample_fmt", "s16p" if d == 16 else "s32p", "-f", "ipod"] + \
               ([] if d == 16 else ["-bits_per_raw_sample", "24"])
    if k == "aac":
        return ["-c:a", "aac", "-b:a", f"{_bitrate(info, quality)}k", "-f", "ipod"]
    b = _bitrate(info, quality)                                              # mp3
    args = ["-c:a", "libmp3lame"] + (["-q:a", "0"] if b == BITRATE_V0 else ["-b:a", f"{b}k"])
    if rate not in _MP3_RATES:
        args += ["-ar", "44100"]
    return args + ["-f", "mp3"]


def _ffmpeg_cmd(exe: str, input_args: list[str], out_args: list[str], tmp: Path) -> list[str]:
    return [exe, "-v", "error", "-nostdin", "-y", *input_args, "-vn", "-map_metadata", "-1", *out_args,
            ffmpeg_path_arg(tmp)]


def _ffmpeg_fail(stderr: bytes | str | None) -> TranscodeError:
    text = (stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else (stderr or "")).strip()
    line = text.splitlines()[-1] if text else ""
    return TranscodeError("ffmpeg could not convert the file" + (f": {line}" if line else "."))


def _ffmpeg_file(cmd: list[str], cancel, progress) -> None:
    """Run ffmpeg file -> file; polls `cancel` and kills the process when it says stop."""
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                creationflags=_flags())
    except OSError as exc:
        raise TranscodeError(f"ffmpeg could not be started: {exc}") from exc
    err = b""
    try:
        while True:
            try:
                _o, err = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel():
                    raise TranscodeCancelled("Cancelled.") from None
    finally:
        if proc.poll() is None:
            proc.kill()
            try:
                proc.communicate(timeout=5)
            except Exception:  # noqa: BLE001
                pass
    if proc.returncode != 0:
        raise _ffmpeg_fail(err)
    if progress is not None:
        progress(1.0)


def _ffmpeg_pcm(cmd: list[str], frames: np.ndarray, cancel) -> None:
    """Pipe raw frames into ffmpeg's stdin."""
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                creationflags=_flags())
    except OSError as exc:
        raise TranscodeError(f"ffmpeg could not be started: {exc}") from exc
    err = b""
    try:
        try:
            for i in range(0, len(frames), _BLOCK):
                if cancel is not None and cancel():
                    raise TranscodeCancelled("Cancelled.")
                proc.stdin.write(np.ascontiguousarray(frames[i:i + _BLOCK]).tobytes())
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass                                                       # ffmpeg quit early: its stderr says why
        t0 = time.monotonic()
        while True:
            try:
                _o, err = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel():
                    raise TranscodeCancelled("Cancelled.") from None
                if time.monotonic() - t0 > 600:
                    raise TranscodeError("ffmpeg took too long and was stopped.") from None
    finally:
        if proc.poll() is None:
            proc.kill()
            try:
                proc.communicate(timeout=5)
            except Exception:  # noqa: BLE001
                pass
    if proc.returncode != 0:
        raise _ffmpeg_fail(err)


# ---- tags ------------------------------------------------------------------------------------------------------
def _tag(tmp: Path, tags: dict | None, cover: bytes | None) -> None:
    from . import tag_writer as tw

    vals = {k: v for k, v in (tags or {}).items() if k in tw.FIELDS and v not in (None, "", 0, 0.0, False)}
    if not vals and not cover:
        return
    try:
        tw.write_tags(tmp, vals, cover=cover or None)
    except tw.TagWriteError as exc:
        raise TranscodeError(f"The tags could not be written to the new file: {exc}") from exc


def read_source_tags(src: str | Path) -> tuple[dict, bytes | None]:
    """(tag values, front cover) of a file, or ({}, None) when it holds none / cannot be read."""
    from . import tag_writer as tw

    try:
        vals = tw.read_values(src)
        cover = tw.read_cover(src)
    except tw.TagWriteError:
        return {}, None
    return {k: v for k, v in vals.items() if k in tw.FIELDS}, cover


# ---- the common shell: temp file, tags, atomic rename ----------------------------------------------------------
def _temp_for(dst: Path) -> Path:
    return dst.with_name(f".{dst.stem}.moum-conv{dst.suffix}")


def _finish(dst: Path, write, tags, cover) -> Path:
    tmp = _temp_for(dst)
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        write(tmp)
        _tag(tmp, tags, cover)
        try:
            os.replace(tmp, dst)
        except PermissionError as exc:
            raise TranscodeError("The new file could not be saved: the destination is locked by another app.") from exc
    except TranscodeError:
        raise
    except PermissionError as exc:
        raise TranscodeError("No permission to write here (read-only or locked).") from exc
    except OSError as exc:
        raise TranscodeError(f"The new file could not be written: {exc.strerror or exc}") from exc
    except Exception as exc:  # noqa: BLE001 - libsndfile / mutagen raise many kinds
        raise TranscodeError(f"The audio could not be converted: {exc}") from exc
    finally:
        for p in (tmp, *tmp.parent.glob(f".{glob.escape(tmp.name)}.*moum-tmp")):     # tag_writer's own temp
            try:
                p.unlink()
            except OSError:
                pass
    return dst


# ---- public: raw audio -----------------------------------------------------------------------------------------
def encode_pcm(frames: np.ndarray, rate: int, dst: Path, fmt: str, quality: dict | None = None,
               tags: dict | None = None, cover: bytes | None = None,
               cancel: Callable[[], bool] | None = None) -> Path:
    """Encode `frames` (int16 or float32, shape (n, channels)) at `rate` Hz into `dst`. Returns `dst`."""
    info = _info(fmt)
    _check_available(info)
    dst = Path(dst)
    a = np.asarray(frames)
    if a.ndim == 1:
        a = a.reshape(-1, 1)
    if a.ndim != 2 or a.shape[1] < 1:
        raise TranscodeError("The audio data has an unexpected shape.")
    if a.dtype not in (np.int16, np.float32):
        a = a.astype(np.float32)
    channels = int(a.shape[1])
    hint = 16 if a.dtype == np.int16 else 24
    if info.key == "mp3" and channels > 2:
        raise TranscodeError("MP3 supports mono and stereo only.")
    use_ffmpeg = info.needs_ffmpeg or (info.key == "mp3" and rate not in _MP3_RATES)
    if use_ffmpeg:
        exe = find_ffmpeg()
        if exe is None:
            raise TranscodeError(f"{info.label} at {int(rate)} Hz needs ffmpeg, which was not found. "
                                 "Install it in Settings > Library.")
        fin = "s16le" if a.dtype == np.int16 else "f32le"
        cmd = _ffmpeg_cmd(exe, ["-f", fin, "-ar", str(int(rate)), "-ac", str(channels), "-i", "pipe:0"],
                          _ffmpeg_out_args(info, quality, rate, hint), _temp_for(dst))

        def write(tmp: Path) -> None:
            cmd[-1] = ffmpeg_path_arg(tmp)
            _ffmpeg_pcm(cmd, a, cancel)
    else:
        params = _sf_params(info, quality, hint)

        def write(tmp: Path) -> None:
            with sf.SoundFile(str(tmp), "w", int(rate), channels, **params) as f:
                for i in range(0, len(a), _BLOCK):
                    if cancel is not None and cancel():
                        raise TranscodeCancelled("Cancelled.")
                    f.write(a[i:i + _BLOCK])
    return _finish(dst, write, tags, cover)


# ---- public: a file --------------------------------------------------------------------------------------------
def encode_file(src: Path, dst: Path, fmt: str, quality: dict | None = None, copy_tags: bool = True,
                cancel: Callable[[], bool] | None = None,
                progress: Callable[[float], None] | None = None) -> Path:
    """Convert the audio file `src` into `dst` (format `fmt`). The tags and the front cover of `src` are
    copied with tag_writer when `copy_tags`. `progress(0..1)`. Returns `dst`."""
    info = _info(fmt)
    _check_available(info)
    src, dst = Path(src), Path(dst)
    if not src.is_file():
        raise TranscodeError("The source file was not found.")
    try:
        if src.resolve() == dst.resolve() or (dst.exists() and os.path.samefile(src, dst)):
            raise TranscodeError("The source and the new file are the same file.")
    except OSError:
        pass
    ext = src.suffix.lower()
    tags, cover = read_source_tags(src) if copy_tags else ({}, None)
    needs_ff = ext in _FFMPEG_SOURCES or info.needs_ffmpeg
    hint = 16
    rate = 44100
    reader = None
    if ext not in _FFMPEG_SOURCES:
        try:
            reader = sf.SoundFile(str(src))
        except Exception as exc:  # noqa: BLE001
            if ext == ".mp3" or ext in (".ogg", ".opus", ".wma"):
                reader = None
                needs_ff = True                                       # ffmpeg may still read it
            else:
                raise TranscodeError(f"The source file cannot be read: {exc}") from exc
    try:
        if reader is not None:
            hint, rate = _subtype_depth(reader.subtype), int(reader.samplerate)
            if info.key == "mp3" and (rate not in _MP3_RATES or reader.channels > 2):
                if reader.channels > 2:
                    raise TranscodeError("MP3 supports mono and stereo only.")
                needs_ff = True
        if needs_ff:
            if find_ffmpeg() is None:
                what = f"{ext} files" if ext in _FFMPEG_SOURCES or reader is None else f"{info.label} at this sample rate"
                raise TranscodeError(f"ffmpeg is needed to convert {what}, but it was not found. "
                                     "Install it in Settings > Library.")
            if reader is not None:
                reader.close()
                reader = None
            cmd = _ffmpeg_cmd(find_ffmpeg(), ["-i", ffmpeg_path_arg(src), "-map", "0:a:0"],
                              _ffmpeg_out_args(info, quality, rate, hint), _temp_for(dst))

            def write(tmp: Path) -> None:
                cmd[-1] = ffmpeg_path_arg(tmp)
                if progress is not None:
                    progress(0.0)
                _ffmpeg_file(cmd, cancel, progress)
        else:
            params = _sf_params(info, quality, hint)

            def write(tmp: Path) -> None:
                total = max(1, int(reader.frames))
                done = 0
                with sf.SoundFile(str(tmp), "w", int(reader.samplerate), int(reader.channels), **params) as w:
                    while True:
                        if cancel is not None and cancel():
                            raise TranscodeCancelled("Cancelled.")
                        block = reader.read(_BLOCK, dtype="float32", always_2d=True)
                        if len(block) == 0:
                            break
                        w.write(block)
                        done += len(block)
                        if progress is not None:
                            progress(min(1.0, done / total))
        return _finish(dst, write, tags, cover)
    finally:
        if reader is not None:
            reader.close()
