r"""Sidebar icons / rail / source icon picker screenshots (sandbox only: _dev/sandbox).
Run:  venv\Scripts\python.exe _dev\shot_sidebar.py   ->  _dev/screens/SB_*.png"""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SB = ROOT / "_dev" / "sandbox"
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "player_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "library" / "Music")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from conftest import register_cjk_fonts  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library import purchase_sources as psrc  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

OUT = ROOT / "_dev" / "screens"
app = QApplication.instance() or QApplication(sys.argv)
register_cjk_fonts()


def pump(sec=0.3):
    t0 = time.time()
    while time.time() - t0 < sec:
        app.processEvents()
        time.sleep(0.02)


def test_image(path: Path) -> Path:
    """A generic picture of my own (orange rounded block with a white wave) - not a brand mark."""
    img = QImage(256, 256, QImage.Format.Format_ARGB32)
    img.fill(QColor("#e07b39"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#fff4e6"))
    p.drawEllipse(56, 56, 144, 144)
    p.setBrush(QColor("#e07b39"))
    p.drawEllipse(96, 96, 64, 64)
    p.end()
    img.save(str(path))
    return path


settings = Settings()
settings.set("sidebar_collapsed", False)
win = MainWindow(settings, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.resize(1280, 1000)
win.show()
pump()
names = {s.name: s.key for s in win.pdb.list_sources()}
if "Local Shop" not in names:
    k = win.add_source("Local Shop")
    win.set_source_icon_image(k, str(test_image(SB / "test_icon.png")))
if "Boomkat" not in names:
    k = win.add_source("Boomkat")
    win.set_source_icon(k, "cassette")
if "Digital Gifts" not in names:
    k = win.add_source("Digital Gifts")
    win.set_source_icon(k, "gift")
if "Cloud Locker" not in names:
    k = win.add_source("Cloud Locker")
    win.set_source_icon(k, "cloud")
# a few songs on the sources, so the counts and the selection show
tracks = list(win.cache.tracks)[:12]
keys = ["bandcamp", "beatport", "cd", psrc.all_sources()[-1].key]
from moum_player.library.player_db import Override  # noqa: E402

for i, t in enumerate(tracks):
    if not t.source:
        try:
            win.pdb.save_overrides([Override(path=t.path, source=keys[i % len(keys)])])
        except Exception as exc:  # noqa: BLE001
            print("override failed", exc)
win._ov = win.pdb.load_overrides()
win._apply_library()
win._refresh_sidebar()
pump()


def shot(name, lang, mode, collapsed, select=None):
    win.set_language(lang)
    if (mode == "dark") != theme.is_dark():
        win.toggle_dark()
    win.set_sidebar_collapsed(collapsed)
    win.set_view("songs")
    if select == "source":
        win.open_source("bandcamp")
    pump(0.5)
    win.grab().save(str(OUT / name))
    sb = win.sidebar.grab()
    sb.save(str(OUT / ("crop_" + name)))
    print(name, win.sidebar.width())


if not theme.is_dark():
    win.toggle_dark()
shot("SB_full_ja_light.png", "ja", "light", False)
shot("SB_full_ja_dark.png", "ja", "dark", False, "source")
shot("SB_rail_ja_light.png", "ja", "light", True, "source")
shot("SB_rail_ja_dark.png", "ja", "dark", True)
shot("SB_full_en_light.png", "en", "light", False, "source")

# the icon picker
win.set_sidebar_collapsed(False)
win.set_language("ja")
if theme.is_dark():
    win.toggle_dark()
win.open_settings("sources")
pump(0.6)
sw = win._settings_win
sw.resize(980, 1000)
mgr = win.settings_panel().sources_mgr
mgr.toggle_picker(names.get("Local Shop") or next(k for k, s in ((s.key, s) for s in psrc.all_sources()) if s.name == "Local Shop"))
pump(0.6)
win.settings_panel()._scroll_to("sources")
pump(0.5)
sw.grab().save(str(OUT / "SB_sources_manager_ja.png"))
print("manager done")
win.close_settings_window()
win.set_sidebar_collapsed(False)
win.set_language("en")
win.close()
