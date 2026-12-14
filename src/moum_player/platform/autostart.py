"""Open at sign-in (Settings › General).

Windows: a value "moum player" in HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run. macOS: a LaunchAgent
plist in ~/Library/LaunchAgents. Other systems: not supported (the row says so).

The checkbox shows the REAL state (the registry value / the plist), not only settings.json - and on Windows
also whether Task Manager's Startup tab has switched the entry off (HKCU\\...\\Explorer\\StartupApproved\\Run).

moum player is started from source (python -m moum_player.main, see run_moum_player.bat); there is no packaged
exe. The sign-in command therefore is `pythonw.exe -c "<put src on sys.path, run main>" [--minimized]`: pythonw
so that no console window appears, and a -c line so that the Run key needs neither a working folder nor
PYTHONPATH. A frozen build (sys.frozen) would start its own exe instead.

All OS access sits behind a small backend object, so tests use a fake one (they never touch the real registry).
"""
from __future__ import annotations

import plistlib
import subprocess
import sys
from pathlib import Path

VALUE_NAME = "moum player"                       # the Run value's name (Task Manager > Startup shows it)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
MAC_LABEL = "moum.player.autostart"
MINIMIZED_FLAG = "--minimized"


# ---- the command ------------------------------------------------------------------------------------------------------
def launch_args(minimized: bool = False, executable: str | None = None, src_dir: str | None = None) -> list[str]:
    """The program and arguments that start moum player: pythonw (no console) + a one-line launcher."""
    if getattr(sys, "frozen", False):
        args = [sys.executable]
    else:
        exe = executable or sys.executable
        if sys.platform == "win32":
            pyw = Path(exe).with_name("pythonw.exe")
            if pyw.is_file():
                exe = str(pyw)
        src = src_dir or str(Path(__file__).resolve().parents[2])
        code = f"import sys; sys.path.insert(0, {src!r}); from moum_player.main import main; raise SystemExit(main())"
        args = [exe, "-c", code]
    if minimized:
        args.append(MINIMIZED_FLAG)
    return args


# ---- the backends -------------------------------------------------------------------------------------------------------
class WinBackend:
    """HKCU Run value + the StartupApproved flag."""

    def __init__(self, value_name: str = VALUE_NAME):
        self.name = value_name

    def read(self) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                v, _t = winreg.QueryValueEx(k, self.name)
                return str(v)
        except OSError:
            return None

    def write(self, args: list[str]) -> None:
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, self.name, 0, winreg.REG_SZ, subprocess.list2cmdline(args))
        self._approve()

    def remove(self) -> None:
        import winreg

        for key in (RUN_KEY, APPROVED_KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, self.name)
            except OSError:
                pass

    def switched_off(self) -> bool:
        """Task Manager's Startup tab (or Settings > Apps > Startup) disabled it: the first byte is odd."""
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY) as k:
                v, _t = winreg.QueryValueEx(k, self.name)
            return bool(v) and bool(v[0] & 1)
        except OSError:
            return False

    def _approve(self) -> None:
        """Turning it on again here also clears an old "disabled" mark of Task Manager."""
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, self.name)
        except OSError:
            pass


class MacBackend:
    """~/Library/LaunchAgents/<label>.plist (RunAtLoad)."""

    def __init__(self, agents_dir: Path | None = None, label: str = MAC_LABEL):
        self.dir = Path(agents_dir) if agents_dir else Path.home() / "Library" / "LaunchAgents"
        self.label = label

    @property
    def path(self) -> Path:
        return self.dir / f"{self.label}.plist"

    def read(self) -> str | None:
        try:
            with open(self.path, "rb") as f:
                data = plistlib.load(f)
        except (OSError, plistlib.InvalidFileException, ValueError):
            return None
        return " ".join(str(a) for a in data.get("ProgramArguments", []))

    def write(self, args: list[str]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.path, "wb") as f:
            plistlib.dump({"Label": self.label, "ProgramArguments": list(args), "RunAtLoad": True,
                           "ProcessType": "Interactive"}, f)

    def remove(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass

    def switched_off(self) -> bool:
        return False


def default_backend():
    """The backend of this OS, or None where Open at sign-in is not available. Tests replace this function."""
    if sys.platform == "win32":
        return WinBackend()
    if sys.platform == "darwin":
        return MacBackend()
    return None


# ---- what the Settings window uses ---------------------------------------------------------------------------------------
class Autostart:
    def __init__(self, backend=None, args_factory=launch_args):
        self.backend = backend if backend is not None else default_backend()
        self._args = args_factory

    def supported(self) -> bool:
        return self.backend is not None

    def is_enabled(self) -> bool:
        """True when the entry exists and the OS has not switched it off."""
        if self.backend is None:
            return False
        try:
            return self.backend.read() is not None and not self.backend.switched_off()
        except Exception:  # noqa: BLE001 - an unreadable registry just reads as "off"
            return False

    def is_minimized(self) -> bool:
        if self.backend is None:
            return False
        try:
            return MINIMIZED_FLAG in (self.backend.read() or "")
        except Exception:  # noqa: BLE001
            return False

    def enable(self, minimized: bool = False) -> bool:
        """Write the entry (or write it again with the other start mode). False when it could not be written."""
        if self.backend is None:
            return False
        try:
            self.backend.write(self._args(minimized=minimized))
        except Exception:  # noqa: BLE001 - e.g. a locked-down registry
            return False
        return True

    def disable(self) -> bool:
        if self.backend is None:
            return True
        try:
            self.backend.remove()
        except Exception:  # noqa: BLE001
            return False
        return True


def started_minimized(argv: list[str] | None = None) -> bool:
    return MINIMIZED_FLAG in (sys.argv[1:] if argv is None else argv)

