"""moum player's own settings.json (in MOUM_PLAYER_APP_DATA_DIR). Never touches deck's settings."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from . import paths

logger = logging.getLogger(__name__)

DEFAULTS: dict = {
    "language": None,          # None = follow the OS on first launch
    "theme": "light",
    "output_device": None,     # {"name": str, "hostapi": str} or None = system default
    "volume": 0.8,
    "shuffle": False,
    "repeat": "off",           # off | all | one
    "deck_db_path": "",        # "" = deck's default location
    "last_view": "songs",
    "sort_key": "title",
    "sort_desc": False,
}


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else paths.settings_path()
        self.data: dict = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        self.data = dict(DEFAULTS)
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            logger.warning("settings.json unreadable; using defaults")
            return
        if not isinstance(raw, dict):
            return
        for key, default in DEFAULTS.items():
            if key not in raw:
                continue
            val = raw[key]
            if default is None or isinstance(val, type(default)) or (isinstance(default, float) and isinstance(val, int)):
                self.data[key] = val
        self.data["volume"] = min(1.0, max(0.0, float(self.data["volume"])))
        if self.data["repeat"] not in ("off", "all", "one"):
            self.data["repeat"] = "off"
        dev = self.data["output_device"]
        if dev is not None and not (isinstance(dev, dict) and isinstance(dev.get("name"), str)):
            self.data["output_device"] = None

    def get(self, key: str):
        return self.data[key]

    def set(self, key: str, value) -> None:
        if key not in DEFAULTS:
            raise KeyError(key)
        self.data[key] = value

    def save(self) -> bool:
        tmp = self.path.with_suffix(".json.tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
            return True
        except OSError:
            logger.warning("could not save settings", exc_info=True)
            return False
