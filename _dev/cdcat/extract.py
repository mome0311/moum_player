r"""Read-only: list CD-source albums from the SANDBOX COPY of the library and dump what the lookup would use.
   venv\Scripts\python.exe -X utf8 _dev\cdcat\extract.py"""
import json, os, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
SB = ROOT / "_dev" / "sandbox_cdcat"
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "app_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "library")
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from moum_player import paths
for p in (paths.app_data_dir(), paths.deck_app_data_dir()):
    assert SB.resolve() in Path(p).resolve().parents, p
from PySide6.QtWidgets import QApplication
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.settings import Settings
from moum_player.ui.main_window import MainWindow
from moum_player.library import album_lookup as al
app = QApplication(sys.argv)
s = Settings()
eng = PlayerEngine(output_factory=lambda: NullOutput(44100), threaded=False)
win = MainWindow(s, eng, device_lister=lambda: [])
t0 = time.time()
while time.time() - t0 < 25:
    app.processEvents(); time.sleep(0.05)
print("tracks", len(win.cache.tracks))
out = []
for a in win.cache.albums():
    if not a.tracks or not a.name: continue
    cd = [t for t in a.tracks if t.source == "cd"]
    if not cd: continue
    ctx = al.make_context("", a.name, a.artist, a.tracks, dict(win._ov), lambda t: win._key(t))
    out.append({"name": a.name, "artist": a.artist, "search_artist": ctx.search_artist, "n": len(a.tracks), "n_cd": len(cd),
      "barcode": ctx.barcode, "mb_release_id": ctx.mb_release_id, "mb_group_id": ctx.mb_group_id,
      "tracks": [{"path": t.path, "title": t.title, "artist": t.artist, "album_artist": t.album_artist, "no": t.track_number,
                  "disc": t.disc_number, "dur": t.duration, "year": t.year, "source": t.source} for t in a.tracks]})
Path(SB / "cd_albums.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print("cd albums", len(out), "tracks", sum(a["n_cd"] for a in out))
os._exit(0)
