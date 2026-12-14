"""Send files to the Recycle Bin (never a permanent delete): SHFileOperationW with FOF_ALLOWUNDO on
Windows. Elsewhere there is no Recycle Bin we can rely on, so nothing is deleted (returns False)."""
from __future__ import annotations

import os
import sys


def recycle(paths: list[str]) -> tuple[list[str], list[str]]:
    """(sent to the Recycle Bin, not sent). A path that no longer exists counts as sent."""
    done, failed = [], []
    for p in paths:
        if not os.path.exists(p):
            done.append(p)
        elif _recycle_one(p):
            done.append(p)
        else:
            failed.append(p)
    return done, failed


def can_recycle(path: str) -> bool:
    """Does the drive of `path` have a Recycle Bin? Only fixed local drives do reliably; on others (network, many
    USB drives) Windows deletes for good without asking, so callers must not rely on the bin there."""
    if sys.platform != "win32":
        return False
    import ctypes

    root = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
    try:
        return ctypes.windll.kernel32.GetDriveTypeW(root) == 3        # DRIVE_FIXED
    except OSError:
        return False


def _recycle_one(path: str) -> bool:
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(None, FO_DELETE, os.path.abspath(path) + "\0\0", None,
                         FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, False, None, None)
    try:
        rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    except OSError:
        return False
    return rc == 0 and not op.fAnyOperationsAborted and not os.path.exists(path)
