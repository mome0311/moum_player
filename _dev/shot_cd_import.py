"""Screenshots of the Import CD window and its Settings rows (sandbox only: fake drive, fake MusicBrainz, tmp data).
Run:  venv\Scripts\python.exe _dev\shot_cd_import.py   ->  _dev/screens/W_*.png"""
import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
tmp = Path(tempfile.mkdtemp(prefix="moum_cd_shots_"))
for k, d in (("MOUM_PLAYER_APP_DATA_DIR", "player"), ("MOUM_DECK_APP_DATA_DIR", "deck"), ("MOUM_PLAYER_MUSIC_DIR", "music")):
    os.environ[k] = str(tmp / d)
    (tmp / d).mkdir()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from conftest import register_cjk_fonts  # noqa: E402
from fake_cd import FakeBackend, FakeFetcher, release_json, small_toc, stub_encoder  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library import cd_meta  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import cd_import_window, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

OUT = ROOT / "_dev" / "screens"
app = QApplication.instance() or QApplication(sys.argv)
register_cjk_fonts()
theme.apply("light")


def pump(cond, timeout=20.0):
    import time
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()


toc = small_toc(6, secs=4)
data = release_json(cd_meta.disc_id(toc), toc, title="Example Album", artist="Example Artist", n=2)
for r in data["releases"]:
    for t, mt in zip(toc.audio_tracks, r["media"][0]["tracks"]):
        mt["title"] = ["Opening", "Second Wind", "Night Drive", "Interlude", "Slow Fade", "Last Light"][t.number - 1]
backend = FakeBackend(toc)
gate = threading.Event()
backend.on_read = lambda lba, n: (gate.wait(30) if lba >= toc.tracks[2].start + 100 else None)
cd_import_window.FETCHER = lambda: FakeFetcher(data)

win = MainWindow(Settings(), PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.cd_backend = backend
win.resize(1200, 800)
win.show()
app.processEvents()
w = win.open_cd_import()
pump(lambda: w.state == "ready")
pump(lambda: w.cover is not None, 5)
w.encoder = stub_encoder
w.fmt = "wav"                       # the stub writes WAV / AIFF / FLAC; the real encoder does AIFF by default
w.resize(900, 720)
w.grab().save(str(OUT / "W_cd_found.png"))
w.start()
pump(lambda: w.state == "ripping" and w.bar.frac > 0.35)
w.grab().save(str(OUT / "W_cd_ripping.png"))
gate.set()
pump(lambda: w.state == "done")
w.grab().save(str(OUT / "W_cd_done.png"))
w.close()
win.open_settings("library")
p = win.settings_panel()
sw = win._settings_win
sw.resize(780, 700)
app.processEvents()
sc = p.scrolls["library"]
anchor = next(r for r in p._rows["library"] if r.label is not None and r.label.text() == "Import CD")
sc.verticalScrollBar().setValue(max(0, anchor.y() - 120))
app.processEvents()
sw.grab().save(str(OUT / "W_settings_cd_import.png"))
print("saved to", OUT, "- sandbox", tmp)
win.close()
