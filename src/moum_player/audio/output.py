"""Output layer. The engine only talks to the `OutputBackend` interface, so playback logic runs
(and is tested) without an audio device. SoundDeviceOutput is the real one."""
from __future__ import annotations

from typing import Callable, Protocol

import numpy as np

# callback(frames) -> float32 array (frames, 2)
RenderCallback = Callable[[int], np.ndarray]


class OutputBackend(Protocol):
    samplerate: int

    def open(self, device: tuple[str, str] | None, samplerate: int | None, render: RenderCallback,
             exclusive: bool = False) -> int:
        """Open the device (name, hostapi) or the system default; returns the actual sample rate.
        `exclusive`: WASAPI exclusive mode; when it cannot be had the output opens in shared mode and sets
        `exclusive_active = False` and `exclusive_fallback` to the reason."""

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
        self.exclusive_active = False
        self.exclusive_fallback = ""

    def open(self, device, samplerate, render, exclusive=False):
        self.device = device
        self.exclusive_active, self.exclusive_fallback = False, ""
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
    """PortAudio output through sounddevice. Only the device layer is faked in tests (needs hardware otherwise)."""

    def __init__(self):
        self.samplerate = 0
        self._stream = None
        self.exclusive_active = False
        self.exclusive_fallback = ""      # why exclusive mode was asked for but is not in use ("" = fine / not asked)

    def open(self, device, samplerate, render, exclusive=False):
        from .devices import (_sd, default_output_name, default_samplerate, exclusive_available, exclusive_rates,
                              exclusive_target, list_output_devices, resolve_device)

        sd = _sd()

        def callback(outdata, frames, time_info, status):  # PortAudio thread
            try:
                outdata[:] = render(frames)
            except Exception:  # noqa: BLE001 - never raise into PortAudio
                outdata.fill(0)

        self.close()
        self.exclusive_active, self.exclusive_fallback = False, ""
        if exclusive:
            self.exclusive_fallback = "unsupported" if not exclusive_available() else ""
        if exclusive and exclusive_available():
            target = exclusive_target(tuple(device) if device else None, list_output_devices(), default_output_name())
            if target is None:
                self.exclusive_fallback = "no_wasapi"
            else:
                try:
                    rate = self._open_exclusive(sd, target, samplerate, callback, default_samplerate, exclusive_rates)
                except Exception as exc:  # noqa: BLE001 - busy device, unsupported format, driver refuses
                    self.exclusive_fallback = f"failed: {exc}"
                else:
                    self.exclusive_active = True
                    self.samplerate = rate
                    return rate
        idx = resolve_device(*device) if device else None
        rate = int(samplerate or default_samplerate(idx))
        self._stream = sd.OutputStream(device=idx, samplerate=rate, channels=2, dtype="float32",
                                       callback=callback, blocksize=0, latency="high")
        self.samplerate = rate
        return rate

    def _open_exclusive(self, sd, target, samplerate, callback, default_samplerate, exclusive_rates) -> int:
        extra = sd.WasapiSettings(exclusive=True)
        last: Exception | None = None
        for rate in exclusive_rates(samplerate, default_samplerate(target.index)):
            try:
                sd.check_output_settings(device=target.index, channels=2, dtype="float32", samplerate=rate,
                                         extra_settings=extra)
                self._stream = sd.OutputStream(device=target.index, samplerate=rate, channels=2, dtype="float32",
                                               callback=callback, blocksize=0, latency="high", extra_settings=extra)
                return rate
            except Exception as exc:  # noqa: BLE001 - this rate / format is not available: try the next
                last = exc
                self._stream = None
        raise last or OSError("no usable sample rate")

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

