"""Windows taskbar identity, so moum player is not grouped with moum deck."""
from __future__ import annotations

import sys


def set_app_user_model_id(app_id: str) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        return True
    except Exception:  # noqa: BLE001
        return False
