r"""(Japanese UI) Open the sandbox library of a real CD run (read-only look) and screenshot Songs / Albums + a playback check.
   venv\Scripts\python.exe _dev\real_cd_library.py run2"""
import os, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "_dev" / "sandbox_cd"
SB = BASE / sys.argv[1]
TAG = sys.argv[1]
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "app_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "library")
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ.pop("QT_QPA_PLATFORM", None)
from moum_player import paths
for p in (paths.app_data_dir(), paths.deck_app_data_dir(), paths.default_music_dir()):
    assert BASE.resolve() in Path(p).resolve().parents, p
from PySide6.QtWidgets import QApplication
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.settings import Settings
from moum_player.ui import i18n, theme
from moum_player.ui.main_window import MainWindow
app = QApplication(sys.argv)
theme.load_fonts()
s = Settings(); i18n.set_language("ja"); theme.apply(s.get("theme")); theme.install(app)
eng = PlayerEngine(output_factory=lambda: NullOutput(44100), threaded=False)
win = MainWindow(s, eng, device_lister=lambda: [])
win.resize(1300, 820); win.show()
def pump(sec):
    t = time.time()
    while time.time() - t < sec:
        app.processEvents(); time.sleep(0.03)
pump(2.5)
OUT = ROOT / "_dev" / "screens"
print("tracks", len(win.cache.tracks), "own", sum(1 for t in win.cache.tracks if getattr(t, "own", False)))
print("albums", [(a.name, len(a.tracks)) for a in win.cache.albums()])
win.set_view("songs"); pump(1.5); win.grab().save(str(OUT / f"CD_{TAG}_library_songs.png"))
win.set_view("albums"); pump(1.5); win.grab().save(str(OUT / f"CD_{TAG}_library.png"))
a = win.cache.albums()[0]
print("art", [win.cache.art_path(t) for t in a.tracks[:1]])
win.set_view("songs"); pump(1)
tr_ = win.cache.tracks
win._play_from(tr_, 2); pump(2.0)
print("engine state", eng.state, "pos", getattr(eng, "position", None))
win.grab().save(str(OUT / f"CD_{TAG}_library_playing.png"))
win.close()
