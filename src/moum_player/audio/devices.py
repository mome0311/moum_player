"""Output device listing. A device is identified by (name, host API name), never by index:
indexes change when hardware is plugged in, and the same name exists once per host API."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DeviceInfo:
    index: int
    name: str
    hostapi: str
    samplerate: float
    channels: int

    @property
    def key(self) -> tuple[str, str]:
        return (self.name, self.hostapi)

    @property
    def label(self) -> str:
        return f"{self.name} ({self.hostapi})"


def _sd():
    import sounddevice as sd
    return sd


def list_output_devices() -> list[DeviceInfo]:
    """Output-capable devices; [] when PortAudio is unavailable."""
    try:
        sd = _sd()
        hostapis = sd.query_hostapis()
        out = []
        for i, d in enumerate(sd.query_devices()):
            if d["max_output_channels"] > 0:
                out.append(DeviceInfo(i, d["name"], hostapis[d["hostapi"]]["name"],
                                      float(d["default_samplerate"]), int(d["max_output_channels"])))
        return out
    except Exception:  # noqa: BLE001 - no PortAudio / no devices
        return []


def resolve_device(name: str, hostapi: str = "") -> int | str | None:
    """Saved (name, host API) -> device index; falls back to the bare name when the pair is gone."""
    sd = _sd()
    if not hostapi:
        return name
    hostapis = sd.query_hostapis()
    for idx, d in enumerate(sd.query_devices()):
        if d["name"] == name and hostapis[d["hostapi"]]["name"] == hostapi and d["max_output_channels"] > 0:
            return idx
    return name


def default_samplerate(device) -> float:
    sd = _sd()
    if device is None:
        device = sd.default.device[1]
    return float(sd.query_devices(device)["default_samplerate"])
