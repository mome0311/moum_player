"""Output layer. The engine only talks to the `OutputBackend` interface, so playback logic runs
(and is tested) without an audio device. SoundDeviceOutput is the real one."""
from __future__ import annotations

from typing import Callable, Protocol

import numpy as np

# callback(frames) -> float32 array (frames, 2)
RenderCallback = Callable[[int], np.ndarray]


class OutputBackend(Protocol):
    samplerate: int

    def open(self, device: tuple[str, str] | None, samplerate: int | None, render: RenderCallback) -> int:
        """Open the device (name, hostapi) or the system default; returns the actual sample rate."""

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def close(self) -> None: ...


class NullOutput:
    """No device. `pull(n)` plays the role of the audio callback (used by tests and for headless runs)."""

    def __init__(self, samplerate: int = 48000):
        self.samplerate = samplerate
        self.running = False
        self.device = None
        self._render: RenderCallback | None = None

    def open(self, device, samplerate, render):
        self.device = device
        self.samplerate = samplerate or self.samplerate
        self._render = render
        return self.samplerate

    def start(self):
        self.running = True

    def stop(self):
        self.running = False

    def close(self):
        self.running = False
        self._render = None

    def pull(self, frames: int) -> np.ndarray:
        return self._render(frames)


class SoundDeviceOutput:
    """PortAudio output through sounddevice. NOT exercised by the automated tests (needs hardware)."""

    def __init__(self):
        self.samplerate = 0
        self._stream = None

    def open(self, device, samplerate, render):
        import sounddevice as sd

        from .devices import default_samplerate, resolve_device

        idx = resolve_device(*device) if device else None
        rate = int(samplerate or default_samplerate(idx))

        def callback(outdata, frames, time_info, status):  # PortAudio thread
            try:
                outdata[:] = render(frames)
            except Exception:  # noqa: BLE001 - never raise into PortAudio
                outdata.fill(0)

        self.close()
        self._stream = sd.OutputStream(device=idx, samplerate=rate, channels=2, dtype="float32",
                                       callback=callback, blocksize=0, latency="high")
        self.samplerate = rate
        return rate

    def start(self):
        if self._stream is not None and not self._stream.active:
            self._stream.start()

    def stop(self):
        if self._stream is not None and self._stream.active:
            self._stream.stop()

    def close(self):
        if self._stream is not None:
            try:
                self._stream.close()
            finally:
                self._stream = None
