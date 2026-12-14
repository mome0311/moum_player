"""Full paths for the programs moum player starts, so a file of the same name in the current folder is never
run instead (Windows looks in the current folder first when a program is started by its name alone)."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def windows_dir() -> str:
    return os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows"


def powershell() -> str:
    """Windows PowerShell, from the Windows folder."""
    return str(Path(windows_dir()) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")


def explorer() -> str:
    return str(Path(windows_dir()) / "explorer.exe")


def which(name: str) -> str | None:
    """Like shutil.which, but only the folders listed in PATH that are full paths: never the current folder,
    and never a relative entry such as "." (which would mean the current folder too)."""
    exts = [""]
    if sys.platform == "win32":
        exts = [e.lower() for e in (os.environ.get("PATHEXT") or ".EXE").split(os.pathsep) if e] or [".exe"]
        if Path(name).suffix.lower() in exts:
            exts = [""]
    for folder in (os.environ.get("PATH") or "").split(os.pathsep):
        folder = folder.strip().strip('"')
        if not folder or not os.path.isabs(folder):
            continue
        for ext in exts:
            p = os.path.join(folder, name + ext)
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p
    return None
