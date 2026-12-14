"""Windows taskbar / jump-list identity of a window (pure ctypes COM, no pywin32 / comtypes).

The process-wide AppUserModelID (platform/appid.py) groups the buttons; this sets the same ID plus the
relaunch properties on the window itself, so the jump list header / a pinned item shows "moum player"
with our icon (not "Python") and starts the app again the right way. Windows only; never raises."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

RELAUNCH_NAME = "moum player"
ICON_PATH = Path(__file__).resolve().parent / "ui" / "assets" / "app_icon.ico"

# PKEY_AppUserModel_* : fmtid {9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}, pid
_FMTID = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"
PID_RELAUNCH_COMMAND, PID_RELAUNCH_ICON, PID_RELAUNCH_NAME, PID_ID = 2, 3, 4, 5
_IID_IPROPERTYSTORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
VT_LPWSTR = 31


def _quote(arg: str) -> str:
    """Windows command-line quoting of one argument (CommandLineToArgvW rules, simple form)."""
    if arg and not any(c in arg for c in ' \t"'):
        return arg
    return '"' + arg.replace('"', '\\"') + '"'


def relaunch_command(orig_argv: list[str] | None = None, executable: str | None = None) -> str:
    """The command line that starts this app again: the interpreter (pythonw.exe when it sits next to
    python.exe) and the original arguments (-m moum_player.main ...)."""
    argv = list(orig_argv if orig_argv is not None else getattr(sys, "orig_argv", None) or sys.argv)
    exe = executable if executable is not None else sys.executable
    args = argv[1:] if argv else []
    if getattr(sys, "frozen", False) and orig_argv is None:
        args = argv[1:]                                  # a bundled exe: no "-m" to keep
    elif not args and executable is None and orig_argv is None:
        args = ["-m", "moum_player.main"]
    p = Path(exe)
    if p.name.lower() == "python.exe":
        w = p.with_name("pythonw.exe")
        try:
            if w.exists():
                p = w
        except OSError:
            pass
    return " ".join([_quote(str(p))] + [_quote(a) for a in args])


def _hwnd_of(widget) -> int:
    return int(widget.winId())


def apply_to_window(widget, app_id: str | None = None) -> bool:
    """Set AppUserModel ID / RelaunchCommand / RelaunchDisplayNameResource / RelaunchIconResource on the
    window of `widget` (shown, so its HWND exists). True when all four were written. Never raises."""
    if sys.platform != "win32":
        return False
    try:
        if app_id is None:
            from . import APP_USER_MODEL_ID as app_id
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.platformName() != "windows":
            return False
        values = {
            PID_ID: app_id,
            PID_RELAUNCH_COMMAND: relaunch_command(),
            PID_RELAUNCH_NAME: RELAUNCH_NAME,
            PID_RELAUNCH_ICON: f"{ICON_PATH},0",
        }
        return _write_props(_hwnd_of(widget), values)
    except Exception:  # noqa: BLE001
        logger.debug("taskbar properties failed", exc_info=True)
        return False



def _types():
    """(ctypes, GUID, PROPERTYKEY, PROPVARIANT, shell32) - built once, with a private shell32 handle."""
    global _T
    if _T is None:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort),
                        ("Data4", ctypes.c_ubyte * 8)]

        class PROPERTYKEY(ctypes.Structure):
            _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

        class PROPVARIANT(ctypes.Structure):      # 24 bytes on x64: vt + 3 reserved words + 16 bytes of data
            _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                        ("r3", ctypes.c_ushort), ("p", ctypes.c_void_p), ("pad", ctypes.c_void_p)]

        shell32 = ctypes.WinDLL("shell32")
        shell32.SHGetPropertyStoreForWindow.argtypes = [ctypes.c_void_p, ctypes.POINTER(GUID),
                                                        ctypes.POINTER(ctypes.c_void_p)]
        shell32.SHGetPropertyStoreForWindow.restype = ctypes.c_long
        _T = (ctypes, GUID, PROPERTYKEY, PROPVARIANT, shell32)
    return _T


_T = None


def _open_store(hwnd: int):
    """(store pointer, vtable) of the window's IPropertyStore, or None."""
    ctypes, GUID, _key, _pv, shell32 = _types()
    iid = GUID()
    ctypes.oledll.ole32.CLSIDFromString(_IID_IPROPERTYSTORE, ctypes.byref(iid))
    store = ctypes.c_void_p()
    hr = shell32.SHGetPropertyStoreForWindow(ctypes.c_void_p(hwnd), ctypes.byref(iid), ctypes.byref(store))
    if hr != 0 or not store.value:
        return None
    # IPropertyStore vtable: 0 QI, 1 AddRef, 2 Release, 3 GetCount, 4 GetAt, 5 GetValue, 6 SetValue, 7 Commit
    vtbl = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    return store, vtbl


def _fmtid():
    ctypes, GUID, *_ = _types()
    g = GUID()
    ctypes.oledll.ole32.CLSIDFromString(_FMTID, ctypes.byref(g))
    return g


def _write_props(hwnd: int, values: dict[int, str]) -> bool:
    ctypes, _guid, PROPERTYKEY, PROPVARIANT, _sh = _types()
    opened = _open_store(hwnd)
    if opened is None:
        return False
    store, vtbl = opened
    set_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY),
                                   ctypes.POINTER(PROPVARIANT))(vtbl[6])
    commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl[7])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
    ok = True
    try:
        fmtid = _fmtid()
        for pid, text in values.items():
            key = PROPERTYKEY(fmtid, pid)
            buf = ctypes.create_unicode_buffer(text)          # SetValue copies the string
            pv = PROPVARIANT()
            pv.vt = VT_LPWSTR
            pv.p = ctypes.cast(buf, ctypes.c_void_p).value
            ok = set_value(store, ctypes.byref(key), ctypes.byref(pv)) == 0 and ok
        ok = commit(store) == 0 and ok
    finally:
        release(store)
    return ok


def read_back(widget) -> dict[int, str]:
    """Verification helper: the four string properties as stored on the window ({} on failure)."""
    if sys.platform != "win32":
        return {}
    try:
        ctypes, _guid, PROPERTYKEY, PROPVARIANT, _sh = _types()
        opened = _open_store(_hwnd_of(widget))
        if opened is None:
            return {}
        store, vtbl = opened
        get_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY),
                                       ctypes.POINTER(PROPVARIANT))(vtbl[5])
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        clear = ctypes.WinDLL("ole32").PropVariantClear
        clear.argtypes = [ctypes.POINTER(PROPVARIANT)]
        out: dict[int, str] = {}
        try:
            fmtid = _fmtid()
            for pid in (PID_ID, PID_RELAUNCH_COMMAND, PID_RELAUNCH_NAME, PID_RELAUNCH_ICON):
                pv = PROPVARIANT()
                key = PROPERTYKEY(fmtid, pid)
                if get_value(store, ctypes.byref(key), ctypes.byref(pv)) == 0:
                    if pv.vt == VT_LPWSTR and pv.p:
                        out[pid] = ctypes.wstring_at(pv.p)
                    clear(ctypes.byref(pv))
        finally:
            release(store)
        return out
    except Exception:  # noqa: BLE001
        return {}
