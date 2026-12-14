r"""_dev/screens/AR_*.png: the Artists page in "Main artist" mode, collaboration / feat. artists, each owning the song (Japanese, dark). Sandbox only: app data / deck data / music under _dev/sandbox_artists; the songs are
synthetic (made-up names) injected into the cache, with generated cover images; no real file or library is read.
   venv\Scripts\python.exe -X utf8 _dev\shot_artists.py"""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SB = ROOT / "_dev" / "sandbox_artists2"
for d in ("app", "deck", "music", "covers"):
    (SB / d).mkdir(parents=True, exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "app")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "music")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
from PySide6.QtWidgets import QApplication

from conftest import register_cjk_fonts
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.library.models import OK, LibraryData, Track
from moum_player.settings import Settings
from moum_player.ui import theme
from moum_player.ui.main_window import MainWindow

app = QApplication(sys.argv)
register_cjk_fonts()
OUT = ROOT / "_dev" / "screens"
OUT.mkdir(parents=True, exist_ok=True)

ALBUMS = {                       # album -> (hue, album artist)
    "Gold Hour": (35, ""), "Night Drive": (250, ""), "Paper Boats": (160, ""), "Quiet Rooms": (320, ""),
    "Duets": (10, ""), "Summer Mix": (200, ""), "Lift": (90, ""), "": (0, ""),
}
ROWS = [                         # title, artist credit, album, track
    ("Gold Hour", "Mira Solis", "Gold Hour", 1), ("Paper Hearts", "MIRA SOLIS", "Gold Hour", 2),
    ("Lights Down", "Mira Solis & Dev Park", "Night Drive", 1),
    ("Open Road", "Mira Solis, Teo Ray, Nia Cole", "Night Drive", 2),
    ("Harbour", "Mira Solis, Juno Reed & Kai Moon", "", 1),
    ("Wake Me Slowly", "Mira Solis feat. Teo Ray", "Gold Hour", 3),
    ("Solo Walk", "Teo Ray", "Paper Boats", 1), ("Low Tide", "Teo Ray", "Paper Boats", 2),
    ("Echo Lane", "Nia Cole", "Quiet Rooms", 1), ("Quiet Rooms", "Nia Cole", "Quiet Rooms", 2),
    ("Mrs. Evergreen", "Simon Vale & Ann Garth", "Duets", 1), ("The Long Way", "Simon Vale & Ann Garth", "Duets", 2),
    ("Afterglow", "Dev Park", "Lift", 1), ("Single Take", "Kai Moon & Lena Fox", "", 1),
    ("Loose Song", "Orla Finch", "", 1),
]


def cover(name: str, hue: int) -> str:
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


def tracks() -> list[Track]:
    art = {a: (cover(a, h) if a else "") for a, (h, _aa) in ALBUMS.items()}
    out = []
    for i, (title, artist, album, n) in enumerate(ROWS):
        out.append(Track(id=i + 1, path=str(SB / "music" / f"{i}.flac"), title=title, artist=artist, album=album,
                         album_artist=ALBUMS[album][1], track_number=n, duration=180.0 + i * 7, art_file=art[album],
                         added_at="2026-11-01T10:00:00", file_format="flac", year=2024))
    return out


def settle(n=15):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.03)


s = Settings()
s.set("theme", "dark")
theme.apply("dark")
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.set_language("ja")
theme.apply("dark")
win.resize(1920, 1080)
win.show()
settle(120)                                   # the start-up library load (empty here) must be done first
win.cache.load(LibraryData(status=OK, tracks=tracks()))
win.view, win.filter = "artists", None
win._refresh_sidebar()
win.refresh()
settle(40)
win.grab().save(str(OUT / "AR2_main_ja_dark.png"))
print("saved AR2_main_ja_dark.png", [c.title + " | " + c.sub for c in win.grid.cmodel.cards])

win.open_artist("Teo Ray")                      # a collab partner: the collab song is among its own songs
settle(40)
print("Teo", [t.title for t in win.songs_pane.tmodel.tracks])
win.grab().save(str(OUT / "AR2_detail_partner_ja_dark.png"))
win.open_artist("Juno Reed")                    # a feat. / collab guest
settle(40)
win.grab().save(str(OUT / "AR2_detail_featured_ja_dark.png"))
sys.stdout.flush()
os._exit(0)
