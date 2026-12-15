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
    "theme": "dark",           # dark | light
    "dark_default_done": True,  # False / missing in an older file: moved to dark once (it saved "light" by default)
    "output_device": None,     # {"name": str, "hostapi": str} or None = system default
    "volume": 0.8,
    "shuffle": False,
    "repeat": "off",           # off | all | one
    "deck_db_path": "",        # "" = deck's default location
    "last_view": "songs",
    "sort_key": "artist",      # the mock-up's default order (artist, album, track number)
    "sort_desc": False,
    "album_sort": "new",       # Albums grid: new | old (date added) | az | artist | year | year_old
    "display_scale": 100,      # 80 / 90 / 100 / 110 / 125 (%), multiplied with the OS scale
    "columns": {"album": True, "genre": False, "year": False, "albumartist": False, "composer": False,
                "comment": False, "format": False, "bpm": True, "key": True, "src": False, "added": True,   # the Columns popover
                "label": False, "cat": False, "bought": False, "price": False, "plays": False, "played": False,
                "skips": False, "rating": False},
    "grid_mode": "grid",       # Albums / Artists / Playlists: grid | list
    "queue_open": False,       # Up next panel shown (hidden until the user opens it)
    "start_maximized": True,   # open filling the screen; remembers whether the window was maximized at close
    "sidebar_width": 232,      # logical px at 100% (drag the border; ui/panel_handle.py), 180-360
    "sidebar_collapsed": False,  # True: the narrow icon-only rail (sidebar_width is kept for expanding again)
    "queue_width": 320,        # logical px at 100% of the Up next panel, 240-480
    "system_title_bar": False,  # True: the OS window frame instead of the custom one (D1)
    # U3: Settings
    "show_splash": True,       # General › Show splash screen
    "close_action": "quit",    # General › Close button: quit | tray (keep playing in the tray icon)
    "tray_hint_shown": False,  # the one-time balloon "keeps playing in the tray" was shown
    "start_minimized_at_signin": False,   # General › Open at sign-in: start in the tray / minimized (the Run entry itself is in the OS)
    "skip_hidden_notified": 0,   # how many songs in skipped folders the "left out of the library" toast last told about
    "skip_folder_names": ["_original"],   # Library › Folder names not to read: never imported, hidden if already in (library/skip_folders.py)
    "watch_folders": False,    # Library › Watch folders (library/folder_watch.py)
    "check_updates": False,    # Online › Check for updates (once a day; library/updates.py)
    "last_update_check": "",   # ISO time of the last successful update check
    "update_notified": "",     # the newest version the daily check already told about
    "show_bpm_key": True,      # moum deck › Show BPM and key
    "show_cues": True,         # moum deck › Show cue points on the seek bar
    "show_deck_playlists": True,  # moum deck › Show deck playlists
    "sources_show_empty": False,  # Import › Show sources with no songs (the sidebar hides them otherwise)
    "deck_auto_refresh": True,  # moum deck › Refresh when moum deck closes (re-read when deck's DB changes)
    "gapless": True,           # Playback › Gapless playback
    "resume": True,            # Playback › Resume where I left off
    "exclusive_mode": False,   # Playback › Exclusive mode (WASAPI exclusive, Windows only)
    "crossfade_sec": 0,        # Playback › Crossfade: 0 = off, 1-12 seconds
    "volume_levelling": "off",  # Playback › Volume levelling: off | track | album
    "artist_grouping": "main",    # Library > Group artists by: main (main artist + featured) | album_artist | tag
    "artist_dont_split": [],      # Library > Artist name exceptions: names that must stay whole ("Tyler, the Creator")
    "artist_also_split": [],      # ... and credits to split on "&" / "," too ("Avicii & Chris Martin")
    "ffmpeg_path": "",         # Library › ffmpeg › Locate… ("" = the usual lookup order)
    "mini_pos": None,          # [x, y] of the mini player
    "mini_pin": True,          # mini player: keep on top
    "settings_section": "general",   # the last tab of the Settings window
    "settings_window_geom": None,    # [x, y, w, h] of the Settings window (None = centred, default size)
    "settings_window_size_v2": False,   # True once the window was closed at the 900 x 680 era; older remembered sizes widen once
    # P2: import
    "import_mode": "copy",     # always copy: imported songs are saved into the library folder (import_dest)
    "import_dest": "",         # "" = ~/Music/moum player (paths.default_music_dir)
    "import_layout": "artist_album_track",   # library/importer.py LAYOUTS
    "remix_folder": True,      # Settings › Library: single remixes go to <original artist>/<remix_folder_name>/
    "remix_folder_name": "Remix",   # that subfolder's name (library/single_remix.py)
    "import_duplicates": "skip",  # skip | import
    "import_fix_garbled": True,   # store the suggested repair of garbled tags (player.db only)
    "import_types": ["flac", "mp3", "m4a", "wav", "aiff", "ogg"],   # Settings › Library › File types
    "deck_register": True,     # moum deck › Add imported folders to moum deck (DECK_CHANGES_PROPOSAL D6)
    "deck_auto_relink": True,  # moum deck › re-point moum deck's rows of songs moum player moved (library/deck_relink.py)
    "deck_send_plays": True,   # moum deck › hand moum player's plays to moum deck's play history (library/deck_outbox.py)
    "deck_playlist_sync_count": 0,   # how many songs moum deck's library had when the playlists were last sent again
    "deck_sent_playlist_ids": [],   # ids of the playlists moum deck was given (to delete the ones removed while sending was off)
    "deck_send_playlists": True,   # moum deck › hand moum player's own playlists to moum deck (player_changes, moum deck 5)
    "deck_send_ratings": True,   # moum deck › give the stars set in moum player to moum deck too (library/deck_outbox.py)
    "last_rescan": "",         # ISO time of the last Rescan library
    "last_import_dir": "",     # where Add folder… / Add files… opened last time
    "analyze_bpm": True,       # a provisional BPM for songs without one (worker thread)
    "health_check": True,      # Library › Check the library regularly (ui/health_check_ui.py)
    "health_last": {},         # the last check's result (library/health_check.HealthReport.to_dict)
    "online_lookup": True,     # Library › Look up covers and tags online (only when a button is pressed)
    "lookup_tick_album": False,    # Online › Tick the album name by default (library/album_lookup.py album_default_tick)
    "lookup_tick_titles": False,   # Online › Tick song titles by default in the album info comparison (library/album_lookup.py)
    "write_tags": True,        # Library › Write changes into the music files (library/tag_writer.py)
    # Convert (Edit > Convert...): library/convert.py, ui/convert_window.py
    "convert_format": "aiff",     # Settings > Library > Convert: default format (library/transcode.FORMATS key)
    "convert_quality": {},        # the last bit depth / bitrate chosen per format: {"aiff": {"bit_depth": 24}, ...}
    "convert_backup": True,       # Settings > Library > Convert: back up the originals outside the library
    "convert_window_geom": None,  # [x, y, w, h] of the Convert window
    "convert_backup_dir": "",     # "" = <Music>/moum player backup (paths.default_backup_dir)
    "export_default_dest": "usb",      # Settings > Export: the destination the panel opens with (usb | hdd | folder)
    "export_default_purpose": "dj",    # ... and the purpose (dj | backup | pc = ui/export_panel.PRESETS keys)
    "export_verify": True,             # compare size + checksum of every copied file with its source
    "export_eject": True,              # eject a removable USB / external drive when the export is done
    "export_last": {},         # Export library: last format / folder / files ({"format", "folder", "file_rekordbox" ...})
    "export_last_run": {},     # the last export that finished (format, destination, options): File > Export again
    # CD import (library/cd_rip.py): the file format is a setting, AIFF by default (transcode.FORMATS keys)
    "cd_import_format": "aiff",   # aiff | wav | flac | alac | mp3 | aac
    "cd_import_bitrate": 256,     # kbps, for mp3 / aac only
    "cd_import_secure": True,     # read every chunk twice and read again when the two differ
    "cd_import_eject": False,     # eject the disc when the import is done
    "cd_import_accuraterip": True,   # check every ripped track against AccurateRip (library/accuraterip.py)
    "cd_import_offset": 0,        # the drive's read offset in samples (AccurateRip's sign), for a drive without its own value
    "cd_import_offset_set": False,   # True once the user typed it / Detect found it (False: a mismatch says "offset not set")
    "cd_import_offsets": {},      # per drive model ("HL-DT-ST DVDRAM GH24NSD5") -> offset; set by Detect and the CD window
}


ARTIST_LIST_MAX = 500          # names per exception list
ARTIST_NAME_MAX = 200          # characters per name


def clean_name_list(v) -> list[str]:
    """An exception list: trimmed single-line strings, no blanks, no repeats (case-insensitive), bounded."""
    out: list[str] = []
    seen: set[str] = set()
    for x in v if isinstance(v, list) else []:
        if not isinstance(x, str):
            continue
        n = " ".join(x.split())[:ARTIST_NAME_MAX].strip()
        if n and n.casefold() not in seen:
            seen.add(n.casefold())
            out.append(n)
    return out[:ARTIST_LIST_MAX]


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else paths.settings_path()
        self.data: dict = dict(DEFAULTS)
        self._unread = False             # the file is there but could not be read: kept aside before the next save
        self.load()

    def load(self) -> None:
        self.data = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                     for k, v in DEFAULTS.items()}
        self._unread = False
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            logger.warning("settings.json unreadable; using defaults (the file is kept aside before it is replaced)")
            self._unread = True
            return
        if not isinstance(raw, dict):
            logger.warning("settings.json is not a settings file; using defaults (the file is kept aside)")
            self._unread = True
            return
        for key, default in DEFAULTS.items():
            if key not in raw:
                continue
            val = raw[key]
            if default is None or isinstance(val, type(default)) or (isinstance(default, float) and isinstance(val, int)):
                self.data[key] = val
        self.data["volume"] = min(1.0, max(0.0, float(self.data["volume"])))
        if self.data["theme"] not in ("dark", "light"):
            self.data["theme"] = "dark"
        if not raw.get("dark_default_done"):
            # older versions saved "light" as their default: move them to the new default (dark) once;
            # a later choice of light in Settings is kept
            self.data["theme"] = "dark"
            self.data["dark_default_done"] = True
        if self.data["repeat"] not in ("off", "all", "one"):
            self.data["repeat"] = "off"
        if self.data["display_scale"] not in (80, 90, 100, 110, 125):
            self.data["display_scale"] = 100
        if self.data["grid_mode"] not in ("grid", "list"):
            self.data["grid_mode"] = "grid"
        for key, (lo, hi) in (("sidebar_width", (180, 360)), ("queue_width", (240, 480))):
            v = self.data[key]
            self.data[key] = DEFAULTS[key] if isinstance(v, bool) else min(hi, max(lo, v))
        if not isinstance(self.data["sidebar_collapsed"], bool):
            self.data["sidebar_collapsed"] = False
        cols = dict(DEFAULTS["columns"])
        cols.update({k: v for k, v in self.data["columns"].items() if k in cols and isinstance(v, bool)})
        self.data["columns"] = cols
        if self.data["close_action"] not in ("quit", "tray"):
            self.data["close_action"] = "quit"
        mp = self.data["mini_pos"]
        if mp is not None and not (isinstance(mp, list) and len(mp) == 2 and all(isinstance(v, int) for v in mp)):
            self.data["mini_pos"] = None
        self.data["import_mode"] = "copy"     # "Keep in place" is no longer offered (older settings had it)
        if self.data["import_duplicates"] not in ("skip", "import"):
            self.data["import_duplicates"] = "skip"
        from .library import single_remix
        from .library.importer import LAYOUTS, TYPES

        if not isinstance(self.data["remix_folder"], bool):
            self.data["remix_folder"] = True
        self.data["remix_folder_name"] = (single_remix.valid_dir_name(self.data["remix_folder_name"])
                                          or single_remix.DEFAULT_DIR)

        if self.data["import_layout"] not in LAYOUTS:
            self.data["import_layout"] = DEFAULTS["import_layout"]
        self.data["import_types"] = [t for t in TYPES if t in (self.data["import_types"] or [])]
        if self.data["cd_import_format"] not in ("aiff", "wav", "flac", "alac", "mp3", "aac"):
            self.data["cd_import_format"] = DEFAULTS["cd_import_format"]
        if self.data["cd_import_bitrate"] not in (128, 192, 256, 320):
            self.data["cd_import_bitrate"] = DEFAULTS["cd_import_bitrate"]
        if not isinstance(self.data["cd_import_offset"], int) or isinstance(self.data["cd_import_offset"], bool):
            self.data["cd_import_offset"] = 0
        self.data["cd_import_offset"] = max(-5000, min(5000, self.data["cd_import_offset"]))
        self.data["cd_import_offsets"] = {k: max(-5000, min(5000, v)) for k, v in self.data["cd_import_offsets"].items()
                                          if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)}
        if self.data["convert_format"] not in ("aiff", "wav", "flac", "alac", "mp3", "aac"):   # transcode.FORMATS
            self.data["convert_format"] = DEFAULTS["convert_format"]
        if not isinstance(self.data["lookup_tick_album"], bool):
            self.data["lookup_tick_album"] = False
        if not isinstance(self.data["lookup_tick_titles"], bool):
            self.data["lookup_tick_titles"] = False
        if not isinstance(self.data["exclusive_mode"], bool):
            self.data["exclusive_mode"] = False
        xf = self.data["crossfade_sec"]
        self.data["crossfade_sec"] = 0 if isinstance(xf, bool) or not isinstance(xf, (int, float)) \
            else max(0, min(12, int(xf)))
        if self.data["volume_levelling"] not in ("off", "track", "album"):
            self.data["volume_levelling"] = "off"
        if not isinstance(self.data["export_last_run"], dict):
            self.data["export_last_run"] = {}
        if self.data["export_default_dest"] not in ("usb", "hdd", "folder"):
            self.data["export_default_dest"] = DEFAULTS["export_default_dest"]
        if self.data["export_default_purpose"] not in ("dj", "backup", "pc"):
            self.data["export_default_purpose"] = DEFAULTS["export_default_purpose"]
        if self.data["artist_grouping"] not in ("main", "album_artist", "tag"):
            self.data["artist_grouping"] = DEFAULTS["artist_grouping"]
        for key in ("artist_dont_split", "artist_also_split"):
            self.data[key] = clean_name_list(self.data[key])
        from .library import skip_folders
        v = self.data["skip_folder_names"]
        self.data["skip_folder_names"] = skip_folders.clean(v) if isinstance(v, list) else list(skip_folders.DEFAULT_NAMES)
        ids = self.data["deck_sent_playlist_ids"]
        self.data["deck_sent_playlist_ids"] = sorted({i for i in ids if isinstance(i, int) and not isinstance(i, bool)}) \
            if isinstance(ids, list) else []
        dev = self.data["output_device"]
        if dev is not None and not (isinstance(dev, dict) and isinstance(dev.get("name"), str)):
            self.data["output_device"] = None

    def get(self, key: str):
        return self.data[key]

    def set(self, key: str, value) -> None:
        if key not in DEFAULTS:
            raise KeyError(key)
        self.data[key] = value

    def _keep_aside(self) -> None:
        """A settings file that could not be read is copied to settings.json.broken-<time> before it is replaced, so
        the person's folders and lists can still be found in it (review B18)."""
        import shutil
        import time

        if not self.path.is_file():
            self._unread = False
            return
        aside = self.path.with_name(f"{self.path.name}.broken-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(self.path, aside)            # OSError: not saved this time, tried again next time
        logger.warning("unreadable settings kept as %s", aside.name)
        self._unread = False

    def save(self) -> bool:
        tmp = self.path.with_suffix(".json.tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self._unread:
                self._keep_aside()
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(json.dumps(self.data, indent=2, ensure_ascii=False))
                f.flush()
                os.fsync(f.fileno())              # a power cut never leaves an empty settings file (review B18)
            os.replace(tmp, self.path)
            return True
        except OSError:
            logger.warning("could not save settings", exc_info=True)
            return False
