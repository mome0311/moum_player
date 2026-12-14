r"""Phase A screenshots (sandbox only: _dev/sandbox + fake drive + mocked fetcher).
Run:  venv\Scripts\python.exe _dev\shot_polish.py   ->  _dev/screens/A_*.png"""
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

from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402

from conftest import register_cjk_fonts  # noqa: E402
from fake_cd import FakeBackend, FakeFetcher, release_json, small_toc  # noqa: E402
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
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()


toc = small_toc(6, secs=4)
data = release_json(cd_meta.disc_id(toc), toc, title="Example Album", artist="Example Artist", n=1)
cd_import_window.FETCHER = lambda: FakeFetcher(data)
win = MainWindow(Settings(), PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.set_language("ja")
win.cd_backend = FakeBackend(toc)
win.resize(1280, 800)
win.show()
app.processEvents()
win.set_view("albums")
for name, open_ in (("narrow", True), ("wide", False)):
    win.set_queue_open(open_)
    pump(lambda: False, 0.4)
    win.grab().save(str(OUT / f"A_search_{name}_ja.png"))
    sb = win.page.search_box
    print(name, sb.width(), repr(sb.edit.placeholderText()))

w = win.open_cd_import()
pump(lambda: w.state == "ready")
pump(lambda: w.cover is not None, 5)
w.resize(900, 720)
big = SB / "too_large.png"
with open(big, "wb") as fh:                         # sparse file, 30 MB + 1
    fh.write(b"\x89PNG\r\n\x1a\n")
    fh.truncate(cd_import_window.MAX_COVER_BYTES + 1)
QFileDialog.getOpenFileName = lambda *a, **k: (str(big), "")
w.choose_btn.click()
app.processEvents()
print(w.cover_msg.text())
w.grab().save(str(OUT / "A_cd_too_large_ja.png"))
w.close()
big.unlink()
win.set_language("en")
win.close()
