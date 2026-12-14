"""Screenshots: moum deck follows moum player (Tidy preview marking moum deck songs; Settings > moum deck with relinks
waiting while moum deck is "running"). Light, Japanese, offscreen. Safety: builds its OWN synthetic world in
_dev/sandbox/dk_run (a synthetic deck database, short synthetic files); never %APPDATA%, never the real library.
Output: _dev/screens/DK_*.png

    venv\\Scripts\\python _tools\\screenshots\\shoot_dk.py
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
RUN = REPO / "_dev" / "sandbox" / "dk_run"
OUT = REPO / "_dev" / "screens"
shutil.rmtree(RUN, ignore_errors=True)
for d in ("player_data", "deck_data", "Music"):
    (RUN / d).mkdir(parents=True)
OUT.mkdir(parents=True, exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(RUN / "player_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(RUN / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(RUN / "Music")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests")]

from PySide6.QtCore import QLockFile  # noqa: E402
from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from moum_player import paths  # noqa: E402
from moum_player.audio.devices import DeviceInfo  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library import deck_sync  # noqa: E402
from moum_player.library.player_db import LibRow  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402
from p2_helpers import make_song  # noqa: E402
from synth import make_deck_db  # noqa: E402

assert str(paths.app_data_dir()).startswith(str(RUN))
root = Path(os.environ["MOUM_PLAYER_MUSIC_DIR"])
SONGS = [  # title, artist, in moum deck?
    ("Levels (Dua Remix)", "Avicii", True), ("Strobe (Mk Edit)", "deadmau5", True), ("Opus (Q Bootleg)", "Eric Prydz", True),
    ("Cola (Z Flip)", "CamelPhat", False), ("Satisfaction (Y Remix)", "Benny Benassi", False),
]
rows, lib = [], []
for i, (title, artist, deck) in enumerate(SONGS):
    f = make_song(root / "misc" / f"{i + 1:02d}.flac", title, artist, "", value=0.1 + i / 50)
    lib.append(LibRow(path=str(f), title=title, artist=artist, album=""))
    if deck:
        rows.append({"rel_path": str(f), "title": title, "artist": artist, "album": "", "duration_sec": 1.0})
db = make_deck_db(paths.default_deck_db_path(), rows)

app = QApplication([])
theme.load_fonts()
for f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc", "meiryo.ttc", "meiryob.ttc"):
    if Path("C:/Windows/Fonts/" + f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f)
s = Settings()
s.set("theme", "light")
s.set("language", "ja")
s.set("resume", False)
s.save()
i18n.set_language("ja")
theme.apply("light")
deck_sync._process_running = lambda: False            # no lock file = an older deck: never start PowerShell here
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(4000), threaded=False),
                 device_lister=lambda: [DeviceInfo(0, "Speakers", "Windows WASAPI", 48000, 2)])
win.resize(1920, 1080)
win.show()
win.pdb.add_library(lib)
win._own_changed()


def settle(n=6):
    for _ in range(n):
        app.processEvents()


def wait(cond, ms=15000):
    import time

    t0 = time.monotonic()
    while not cond() and time.monotonic() - t0 < ms / 1000:
        app.processEvents()
        time.sleep(0.02)
    settle()


settle()
# 1. Tidy single remixes: the preview marks the moum deck songs
win.open_tidy_remixes()
wait(lambda: win.overlay is not None and hasattr(win.overlay.panel, "move_btn"))
settle(10)
win.grab().save(str(OUT / "DK_tidy_preview_ja.png"))
print("saved DK_tidy_preview_ja.png")

# 2. the files move while moum deck is closed (auto-update off, so the records wait); then moum deck "opens" (its lock is
# held): Settings > moum deck shows them waiting. (With moum deck open, Tidy itself holds moum deck's songs back.)
win.set_setting("deck_auto_relink", False)
panel = win.overlay.panel
panel.move_btn.click()
wait(lambda: not win.deck_relink.running and not win._jobs and win.overlay is None)
win.set_setting("deck_auto_relink", True)
q = QLockFile(str(paths.default_deck_db_path().parent / deck_sync.LOCK_NAME))
q.setStaleLockTime(0)
assert q.tryLock(0)
win.deck_relink.poll()
settle(10)
print("toast:", win.toast.message)
win.grab().save(str(OUT / "DK_toast_pending_ja.png"))
win.open_settings("deck")
settle(10)
sw = win._settings_win
sw.resize(720, 1000)                                   # tall enough to show the whole moum deck tab (no scrolling)
win._hide_toasts()
settle(10)
sw.grab().save(str(OUT / "DK_settings_pending_ja.png"))
print("saved DK_settings_pending_ja.png", sw.size())
before = sqlite3.connect(db).execute("SELECT group_concat(rel_path) FROM tracks").fetchone()[0]
q.unlock()
win.deck_relink.poll()
wait(lambda: not win.deck_relink.running and not win._jobs)
settle(10)
print("toast after close:", win.toast.message)
print("deck rows moved:", before != sqlite3.connect(db).execute("SELECT group_concat(rel_path) FROM tracks").fetchone()[0])
win.grab().save(str(OUT / "DK_toast_done_ja.png"))
win.close()
