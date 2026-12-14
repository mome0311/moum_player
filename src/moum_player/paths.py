"""Storage locations. Nothing here creates moum deck's folder: the deck data is only ever read."""
from __future__ import annotations

import os
import sys
from pathlib import Path

PLAYER_DIR_NAME = "moum_player"
DECK_DIR_NAME = "moum_deck"
DECK_DB_FILENAME = "local_library.db"


def _os_base() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))


def app_data_dir() -> Path:
    """moum player's own folder (settings.json). `MOUM_PLAYER_APP_DATA_DIR` overrides it
    (tests always set it). Created on demand."""
    override = os.environ.get("MOUM_PLAYER_APP_DATA_DIR")
    path = Path(override) if override else _os_base() / PLAYER_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def deck_app_data_dir() -> Path:
    """Where moum deck keeps its data. Same override name as deck itself
    (`MOUM_DECK_APP_DATA_DIR`). Never created by the player."""
    override = os.environ.get("MOUM_DECK_APP_DATA_DIR")
    return Path(override) if override else _os_base() / DECK_DIR_NAME


def default_deck_db_path() -> Path:
    return deck_app_data_dir() / DECK_DB_FILENAME


def settings_path() -> Path:
    return app_data_dir() / "settings.json"


def default_backup_dir() -> Path:
    """Where Convert puts the original files it replaced: <Music>/moum player backup, next to (never inside)
    the library folder."""
    return default_music_dir().parent / "moum player backup"


def default_music_dir() -> Path:
    """Where "Copy and organise" puts imported songs unless Settings › Library says otherwise:
    ~/Music/moum player. `MOUM_PLAYER_MUSIC_DIR` overrides it (tests always set it). Not created
    here - only when something is copied into it."""
    override = os.environ.get("MOUM_PLAYER_MUSIC_DIR")
    return Path(override) if override else Path.home() / "Music" / "moum player"
