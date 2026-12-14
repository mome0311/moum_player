r"""_dev/screens/OR_*.png: an album whose pre-conversion copies sit in an `_original` folder (shown once now), and the
Settings > Library row. Japanese, dark, 1920x1080. Sandbox only (_dev/sandbox_original): synthetic wav files, a
sandbox deck database, generated covers; no real file or library is read.
   venv\Scripts\python.exe -X utf8 _dev\shot_original.py"""
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SB = ROOT / "_dev" / "sandbox_original"
shutil.rmtree(SB, ignore_errors=True)
for d in ("app", "deck", "music", "covers"):
    (SB / d).mkdir(parents=True, exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "app")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "music")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
from PySide6.QtWidgets import QApplication

from conftest import register_cjk_fonts
from moum_player import paths
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.settings import Settings
from moum_player.ui import theme
from moum_player.ui.main_window import MainWindow
from synth import make_deck_db, write_audio

app = QApplication(sys.argv)
register_cjk_fonts()
OUT = ROOT / "_dev" / "screens"
OUT.mkdir(parents=True, exist_ok=True)


def settle(n=15):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.03)


def cover(name, hue):
    p = SB / "covers" / f"{name}.png"
    img = QImage(400, 400, QImage.Format.Format_RGB32)
    g = QLinearGradient(0, 0, 400, 400)
    g.setColorAt(0, QColor.fromHsv(hue, 150, 235))
    g.setColorAt(1, QColor.fromHsv((hue + 50) % 360, 200, 110))
    pt = QPainter(img)
    pt.fillRect(img.rect(), g)
    pt.end()
    img.save(str(p))
    return str(p)


ALBUMS = [("Gold Hour", "Mira Solis", 35, ["Gold Hour", "Wake Me Slowly", "Paper Hearts", "Higher"]),
          ("Night Drive", "Teo Ray", 250, ["Lights Down", "Open Road", "Harbour"])]
rows, art, n = [], {}, 0
for album, artist, hue, songs in ALBUMS:
    for i, title in enumerate(songs, 1):
        for sub in ("", "_original"):           # the converted file and the pre-conversion copy next to it
            d = SB / "music" / artist / album / sub
            d.mkdir(parents=True, exist_ok=True)
            f = write_audio(d / f"{i:02d} {title}.wav", 8000 * 2, 8000, channels=1, value=0.05, subtype="PCM_16")
            n += 1
            rows.append({"rel_path": str(f), "title": title, "artist": artist, "album": album, "track_number": i,
                         "duration_sec": 200.0 + n, "year": 2024, "file_format": "wav"})
            art[n] = cover(album, hue)
make_deck_db(paths.default_deck_db_path(), rows)

s = Settings()
s.set("theme", "dark")
theme.apply("dark")
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.set_language("ja")
theme.apply("dark")
win.resize(1920, 1080)
win.show()
settle(60)
win._art_files = art
win.load_library(force=True)
win.view, win.filter = "albums", None
win._refresh_sidebar()
win.refresh()
settle(40)
print("tracks shown", len(win.cache.tracks), "of", len(rows), "| toast:", win.toast_text())
a = next(a for a in win.cache.albums() if a.name == "Gold Hour")
from moum_player.library.cache import album_key
key = album_key(a.tracks[0])
win.open_album(key)
settle(40)
win.grab().save(str(OUT / "OR_album_ja_dark.png"))
print("album rows", len(win._list_tracks))

win.open_settings("library")
settle(40)
sw = win._settings_win
p = sw.panel
p.scrolls["library"].ensureWidgetVisible(p.controls["Folder names not to read"], 0, 80)
settle(20)
sw.grab().save(str(OUT / "OR_settings_ja.png"))
print("settings", sw.size())
win.open_skip_folders()
settle(30)
win.overlay.panel.grab().save(str(OUT / "OR_editor_ja.png"))
sys.stdout.flush()
os._exit(0)
