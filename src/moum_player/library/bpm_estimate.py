"""A rough BPM for songs moum deck has not analysed yet - shown as a provisional value, enough to
sort and browse by tempo. moum deck's analysis replaces it as soon as deck has one.

Method: the middle 60 s, mono at 11,025 Hz -> RMS energy flux (window 1024 / hop 512) -> autocorrelation over 60-200 BPM -> folded
into 70-180 BPM. Vectorised with numpy. Qt-free.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np

RATE = 11025
WINDOW = 1024
HOP = 512
MID_SEC = 30.0
BPM_MIN, BPM_MAX = 60.0, 200.0
PREF_MIN, PREF_MAX = 70.0, 180.0


def estimate_tempo(samples: np.ndarray, rate: int = RATE) -> float | None:
    """Mono float samples -> BPM (one decimal), or None when there is no clear beat."""
    if samples is None or len(samples) < rate * 5:
        return None
    x = np.asarray(samples, dtype=np.float64)
    n = 1 + (len(x) - WINDOW) // HOP
    if n < 4:
        return None
    idx = np.arange(WINDOW)[None, :] + HOP * np.arange(n)[:, None]
    energy = np.sqrt(np.mean(x[idx] ** 2, axis=1))
    flux = np.diff(energy)
    flux[flux < 0] = 0.0
    fr = rate / HOP
    lo, hi = max(1, int(fr * 60.0 / BPM_MAX)), min(len(flux) - 1, int(fr * 60.0 / BPM_MIN))
    if hi <= lo:
        return None
    scores = {}
    for lag in range(lo - 1, hi + 2):
        if 0 < lag < len(flux):
            a, b = flux[:-lag], flux[lag:]
            d = a.std() * b.std()
            scores[lag] = float(np.mean((a - a.mean()) * (b - b.mean())) / d) if d > 1e-12 else 0.0
    best = max((lag for lag in scores if lo <= lag <= hi), key=scores.get)
    if scores[best] <= 0:
        return None
    lag = float(best)
    y0, y1, y2 = scores.get(best - 1), scores[best], scores.get(best + 1)
    if y0 is not None and y2 is not None:
        den = y0 - 2 * y1 + y2
        if abs(den) > 1e-12:
            delta = 0.5 * (y0 - y2) / den
            if -1.0 < delta < 1.0:
                lag += delta
    bpm = fr * 60.0 / lag
    while bpm < PREF_MIN:
        bpm *= 2
    while bpm > PREF_MAX:
        bpm /= 2
    return round(bpm, 1)


def _mono_resampled(data: np.ndarray, sr: int) -> np.ndarray:
    mono = data.mean(axis=1) if data.ndim == 2 else data
    if sr == RATE:
        return mono
    # linear interpolation is plenty for an energy envelope
    n = int(len(mono) * RATE / sr)
    return np.interp(np.linspace(0, len(mono) - 1, n), np.arange(len(mono)), mono)


def _decode_middle(path: str, duration: float) -> np.ndarray | None:
    """The middle 60 s of the file, mono at RATE."""
    from ..audio.sources import FFMPEG_EXTENSIONS, ffmpeg_path_arg, find_ffmpeg

    ext = Path(path).suffix.lower()
    if ext not in (".m4a", ".alac", ".aac"):
        try:
            import soundfile as sf

            with sf.SoundFile(path) as f:
                sr = int(f.samplerate)
                total = f.frames if f.frames > 0 else int(duration * sr)
                mid, half = total // 2, int(MID_SEC * sr)
                start = max(0, mid - half)
                f.seek(start)
                data = f.read(min(total - start, 2 * half), dtype="float32", always_2d=True)
            return _mono_resampled(data, sr)
        except Exception:  # noqa: BLE001 - libsndfile could not read it: try ffmpeg
            if ext not in FFMPEG_EXTENSIONS:
                return None
    exe = find_ffmpeg()
    if exe is None:
        return None
    start = max(0.0, duration / 2 - MID_SEC) if duration else 0.0
    cmd = [exe, "-v", "error", "-nostdin", "-ss", f"{start:.2f}", "-t", f"{2 * MID_SEC:.0f}", "-i", ffmpeg_path_arg(path),
           "-vn", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=60, creationflags=flags).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    usable = len(out) - len(out) % 4
    return np.frombuffer(out[:usable], dtype="<f4") if usable else None


def analyze_file(path: str, duration: float = 0.0) -> float | None:
    """A provisional BPM for one file (None: could not decode / no clear beat). Never raises."""
    try:
        samples = _decode_middle(path, duration)
        return estimate_tempo(samples) if samples is not None else None
    except Exception:  # noqa: BLE001 - one odd file never stops the batch
        return None
