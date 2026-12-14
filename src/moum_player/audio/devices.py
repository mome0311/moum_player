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


# ---- exclusive mode (WASAPI exclusive, Windows) ---------------------------------------------------------------------
def is_wasapi(hostapi: str) -> bool:
    return "wasapi" in (hostapi or "").lower()


def _same_endpoint(a: str, b: str) -> bool:
    """MME / DirectSound cut device names at 31 characters; WASAPI has the whole name."""
    a, b = a.casefold().strip(), b.casefold().strip()
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= 20 and long_.startswith(short)


def exclusive_target(device: tuple[str, str] | None, devices: list[DeviceInfo],
                     default_name: str = "") -> DeviceInfo | None:
    """The WASAPI device exclusive mode would use for the chosen output: the chosen one when it already is WASAPI,
    else the WASAPI device of the same endpoint. `device` None = the system default (`default_name`: its name,
    "" = the first WASAPI device, which PortAudio lists as the host API's default). None when there is none."""
    wasapi = [d for d in devices if is_wasapi(d.hostapi)]
    if not wasapi:
        return None
    if device is None:
        if default_name:
            for d in wasapi:
                if _same_endpoint(d.name, default_name):
                    return d
        return wasapi[0]
    name, api = device
    if is_wasapi(api):
        return next((d for d in wasapi if d.name == name), None)
    return next((d for d in wasapi if _same_endpoint(d.name, name)), None)


def default_output_name() -> str:
    """Name of the system's default output device ("" when unknown)."""
    try:
        sd = _sd()
        return str(sd.query_devices(sd.default.device[1])["name"])
    except Exception:  # noqa: BLE001
        return ""


def exclusive_available() -> bool:
    """Exclusive mode exists on Windows only (macOS CoreAudio hog mode is not supported)."""
    import sys

    return sys.platform == "win32"


EXCLUSIVE_RATES = (44100, 48000, 88200, 96000, 176400, 192000)


def exclusive_rates(first: int | None, default: float) -> list[int]:
    """Sample rates to try for an exclusive stream, best first: the file's rate, the device's own, the usual ones."""
    out: list[int] = []
    for r in (first, int(default) if default else None, 48000, 44100, 96000, 192000, 88200):
        if r and int(r) not in out:
            out.append(int(r))
    return out
