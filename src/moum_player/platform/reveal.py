"""Show a file in the OS file manager (File › Show in folder). Read-only: only opens a window."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def reveal(path: str) -> bool:
    p = Path(path)
    try:
        if sys.platform == "win32":
            if p.exists():
                from .sysexe import explorer

                subprocess.Popen([explorer(), "/select,", os.path.normpath(str(p))])
            elif p.parent.exists():
                os.startfile(str(p.parent))  # noqa: S606 - opens a folder
            else:
                return False
            return True
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        target = p.parent if p.parent.exists() else None
        return bool(target) and QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
    except OSError:
        return False
