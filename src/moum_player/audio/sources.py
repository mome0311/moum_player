"""Decoders. Every source yields float32 frames shaped (n, channels) at its own sample rate.

soundfile (libsndfile) reads wav / aiff / flac, Ogg (Vorbis and Opus) and, with libsndfile >= 1.1, mp3.
m4a / alac (and mp3 / Ogg if libsndfile cannot open them) go through an ffmpeg subprocess, if ffmpeg is
available; otherwise `FormatUnavailable` is raised and the UI shows "cannot play".
"""
from __future__ import annotations

import functools
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

OGG_EXTENSIONS = {".ogg", ".oga", ".opus"}       # Ogg Vorbis / Ogg Opus (libsndfile 1.0.29+ reads both)
SOUNDFILE_EXTENSIONS = {".wav", ".aiff", ".aif", ".flac", ".mp3"} | OGG_EXTENSIONS
FFMPEG_EXTENSIONS = {".m4a", ".alac", ".aac", ".mp3"} | OGG_EXTENSIONS   # mp3 / Ogg: when libsndfile cannot


@functools.lru_cache(maxsize=65536)
def is_opus(path: str) -> bool:
    """Ogg Opus by its content, not only its name: some tools save Opus as .ogg / .oga. The first Ogg page of an
    Opus stream holds "OpusHead" (RFC 7845). Unreadable files: False."""
    ext = os.path.splitext(path or "")[1].lower()
    if ext == ".opus":
        return True
    if ext not in OGG_EXTENSIONS:
        return False
    try:
        with open(path, "rb") as f:
            head = f.read(128)
    except (OSError, ValueError):
        return False
    return head.startswith(b"OggS") and b"OpusHead" in head
SUPPORTED_EXTENSIONS = SOUNDFILE_EXTENSIONS | FFMPEG_EXTENSIONS


class SourceError(Exception):
    """The file cannot be opened / decoded."""


class FormatUnavailable(SourceError):
    """The format needs a decoder that is not installed (ffmpeg)."""


def ffmpeg_path_arg(path) -> str:
    """A local file for ffmpeg's -i (or as its output): with the file: protocol, so a name that starts with
    something like "concat:" or "subfile," is never read as another protocol (review: OGG note)."""
    return "file:" + os.fspath(path)


def find_ffmpeg() -> str | None:
    """MOUM_PLAYER_FFMPEG, then the lookup order of moum_player.ffmpeg_setup (the player's own copy,
    moum deck's copy, PATH)."""
    env = os.environ.get("MOUM_PLAYER_FFMPEG")
    if env and Path(env).is_file():
        return env
    from .. import ffmpeg_setup

    return ffmpeg_setup.find_ffmpeg()


def can_play(path: str) -> bool:
    """Can this extension be decoded on this machine? (cheap; does not open the file)"""
    ext = Path(path).suffix.lower()
    if ext in SOUNDFILE_EXTENSIONS:
        return True
    return ext in FFMPEG_EXTENSIONS and find_ffmpeg() is not None


class SoundFileSource:
    def __init__(self, path: str):
        try:
            self._f = sf.SoundFile(path)
        except Exception as exc:  # noqa: BLE001 - libsndfile raises RuntimeError / LibsndfileError
            raise SourceError(str(exc)) from exc
        self.samplerate = int(self._f.samplerate)
        self.channels = int(self._f.channels)
        self.frames: int | None = int(self._f.frames) if self._f.frames >= 0 else None

    def read(self, n: int) -> np.ndarray:
        try:
            return self._f.read(n, dtype="float32", always_2d=True)
        except Exception as exc:  # noqa: BLE001
            raise SourceError(str(exc)) from exc

    def seek(self, frame: int) -> None:
        if self.frames is not None:
            frame = min(max(0, frame), self.frames)
        self._f.seek(frame)

    def close(self) -> None:
        self._f.close()


class FfmpegSource:
    """ffmpeg decodes to float32 stereo at `samplerate` (the output rate), so no resampler is needed."""

    channels = 2

    def __init__(self, path: str, samplerate: int, duration: float | None = None):
        self._exe = find_ffmpeg()
        if self._exe is None:
            raise FormatUnavailable("ffmpeg is not installed")
        self.path = path
        self.samplerate = samplerate
        self.frames = int(duration * samplerate) if duration else None
        self._proc: subprocess.Popen | None = None
        self._start(0.0)

    def _start(self, offset_sec: float) -> None:
        self._kill()
        cmd = [self._exe, "-v", "error", "-nostdin"]
        if offset_sec > 0:
            cmd += ["-ss", f"{offset_sec:.3f}"]
        cmd += ["-i", ffmpeg_path_arg(self.path), "-vn", "-f", "f32le", "-ac", "2", "-ar", str(self.samplerate), "-"]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        try:
            self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                          stdin=subprocess.DEVNULL, creationflags=flags)
        except OSError as exc:
            raise SourceError(str(exc)) from exc

    def read(self, n: int) -> np.ndarray:
        want = n * 8
        buf = b""
        stdout = self._proc.stdout
        while len(buf) < want:
            chunk = stdout.read(want - len(buf))
            if not chunk:
                break
            buf += chunk
        usable = len(buf) - (len(buf) % 8)
        return np.frombuffer(buf[:usable], dtype="<f4").reshape(-1, 2).copy()

    def seek(self, frame: int) -> None:
        self._start(max(0, frame) / self.samplerate)

    def _kill(self) -> None:
        if self._proc is not None:
            try:
                self._proc.kill()
                self._proc.stdout.close()
                self._proc.wait(timeout=2)
            except Exception:  # noqa: BLE001
                pass
            self._proc = None

    def close(self) -> None:
        self._kill()


def open_source(path: str, out_rate: int, duration: float | None = None):
    """Open `path` with the right decoder. Raises SourceError / FormatUnavailable."""
    ext = Path(path).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise SourceError(f"unsupported format: {ext or '(none)'}")
    if not Path(path).is_file():
        raise SourceError("file not found")
    if ext in (".m4a", ".alac", ".aac"):
        return FfmpegSource(path, out_rate, duration)
    try:
        return SoundFileSource(path)
    except SourceError:
        if ext in FFMPEG_EXTENSIONS and find_ffmpeg() is not None:   # mp3 / Ogg that libsndfile cannot open
            return FfmpegSource(path, out_rate, duration)
        raise
