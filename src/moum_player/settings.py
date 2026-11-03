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
    "sort_key": "artist",      # the mock-up's default order (artist, album, track number)
    "sort_desc": False,
    "display_scale": 100,      # 80 / 90 / 100 / 110 / 125 (%), multiplied with the OS scale
    "columns": {"album": True, "bpm": True, "key": True, "src": False},   # the Columns popover
    "grid_mode": "grid",       # Albums / Artists / Playlists: grid | list
    "queue_open": True,        # Up next panel shown
    "system_title_bar": False,  # True: the OS window frame instead of the custom one (D1)
    # U3: Settings
    "show_splash": True,       # General › Show splash screen
    "close_action": "quit",    # General › Close button: quit (tray comes later)
    "show_bpm_key": True,      # moum deck › Show BPM and key
    "show_deck_playlists": True,  # moum deck › Show deck playlists
    "deck_auto_refresh": True,  # moum deck › Refresh when moum deck closes (re-read when deck's DB changes)
    "gapless": True,           # Playback › Gapless playback
    "resume": True,            # Playback › Resume where I left off
    "ffmpeg_path": "",         # Library › ffmpeg › Locate… ("" = the usual lookup order)
    "mini_pos": None,          # [x, y] of the mini player
    "mini_pin": True,          # mini player: keep on top
    "settings_section": "general",
}


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else paths.settings_path()
        self.data: dict = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        self.data = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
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
        if self.data["display_scale"] not in (80, 90, 100, 110, 125):
            self.data["display_scale"] = 100
        if self.data["grid_mode"] not in ("grid", "list"):
            self.data["grid_mode"] = "grid"
        cols = dict(DEFAULTS["columns"])
        cols.update({k: v for k, v in self.data["columns"].items() if k in cols and isinstance(v, bool)})
        self.data["columns"] = cols
        if self.data["close_action"] not in ("quit", "tray"):
            self.data["close_action"] = "quit"
        mp = self.data["mini_pos"]
        if mp is not None and not (isinstance(mp, list) and len(mp) == 2 and all(isinstance(v, int) for v in mp)):
            self.data["mini_pos"] = None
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
