"""Constants and small helpers shared by MainWindow and its mixins."""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt

from ...audio.queue import QueueItem
from ...library import models as lm
from ..i18n import tr, trn


logger = logging.getLogger(__name__)

VIEWS = ("songs", "albums", "artists", "playlists")
VIEW_NAMES = {"songs": lambda: tr("Songs"), "albums": lambda: tr("Albums"), "artists": lambda: tr("Artists"),
              "playlists": lambda: tr("Playlists")}
NOT_YET = "Not available yet: this comes in a later stage of moum player."
EXPORT_AGAIN_TIP = ("Repeats the last export with the same format, destination and options. You see a summary "
                    "and press Start; Change… opens every choice.")
IMPORT_DECK_LATER = "Not available yet: importing from moum deck comes in a later stage of moum player."
OWN_ID_BASE = 1 << 40            # track ids of the player's own songs (deck's ids are small integers)
DECK_RETRY_SEC = 60.0            # pending moum deck registrations are tried again this often
SEEK_STEP = 5.0
QUEUE_MIN_WINDOW = 1180          # window width (logical px, NOT x display size) below which Up next hides
FFMPEG_HELP_URL = "https://ffmpeg.org/download.html"   # only where moum player cannot install ffmpeg itself
# keys a text field keeps for itself (never taken by the window's shortcuts while typing)
_TEXT_KEYS = {Qt.Key.Key_Space, Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
              Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Delete,
              Qt.Key.Key_Backspace}


def open_url(url: str) -> None:
    """The browser (How to install ffmpeg). A module function so tests can replace it; the one way pages are
    opened is update_ui.open_url (review A25)."""
    from .. import update_ui

    update_ui.open_url(url)


def queue_item(t: lm.Track) -> QueueItem:
    return QueueItem(t.id, t.path, t.display_title, t.artist, t.album, t.duration,
                     album_key=t.album.casefold().strip(), track_number=t.track_number, disc_number=t.disc_number)




def plural(n: int, word: str) -> str:
    """"1 song" / "48 songs" (Japanese: "48曲"); word: song, album, artist, file."""
    if word == "album":
        return trn("{n:,} album", "{n:,} albums", n)
    if word == "artist":
        return trn("{n:,} artist", "{n:,} artists", n)
    if word == "file":
        return trn("{n:,} file", "{n:,} files", n)
    if word == "playlist":
        return trn("{n:,} playlist", "{n:,} playlists", n)
    return trn("{n:,} song", "{n:,} songs", n)


def total_text(sec: float) -> str:
    """Header totals: "4 h" from an hour on (as the mock-up), else "41 min"; under a minute "0:24" (not "0 min")."""
    if 0 < sec < 60:
        return f"0:{int(sec):02d}"
    return tr("{n} h", n=round(sec / 3600)) if sec >= 3600 else tr("{n} min", n=round(sec / 60))
