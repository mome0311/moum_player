r"""Screenshots for the cover-retry / header-width fixes (sandbox only: _dev/sandbox + fake drive + mocked fetcher).
Run:  venv\\Scripts\python.exe _dev\shot_fix.py   ->  _dev/screens/FIX_*.png"""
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

from PySide6.QtWidgets import QApplication  # noqa: E402

from conftest import register_cjk_fonts  # noqa: E402
from fake_cd import FakeBackend, FakeFetcher, release_json, small_toc  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library import cd_meta  # noqa: E402
from moum_player.library.online_lookup import OfflineError  # noqa: E402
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


class Flaky(FakeFetcher):
    broken = True

    def get_bytes(self, url):
        if self.broken:
            raise OfflineError("CERTIFICATE_VERIFY_FAILED")
        return super().get_bytes(url)


toc = small_toc(6, secs=4)
data = release_json(cd_meta.disc_id(toc), toc, title="Example Album", artist="Example Artist", n=1)
fetcher = Flaky(data)
cd_import_window.FETCHER = lambda: fetcher


def mk():
    return MainWindow(Settings(), PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])


win = mk()
win.set_language("ja")
win.cd_backend = FakeBackend(toc)
win.resize(1280, 800)
win.show()
app.processEvents()
w = win.open_cd_import()
pump(lambda: w.cover_state == "failed")
w.resize(900, 720)
app.processEvents()
w.grab().save(str(OUT / "FIX_cover_failed.png"))
fetcher.broken = False
w.cover_retry_btn.click()
pump(lambda: w.cover is not None, 5)
w.grab().save(str(OUT / "FIX_cover_retry_ok.png"))
w.close()
for lang in ("en", "ja"):
    win.set_language(lang)
    win.resize(1280, 800)
    win.set_queue_open(True)
    win.set_view("albums")
    app.processEvents()
    pump(lambda: False, 0.3)
    win.grab().save(str(OUT / f"FIX_albums_header_{lang}.png"))
    h = win.page.heading
    print(lang, h.lines(), h.width(), win.page.width(), win.queue_panel.isVisible())
win.set_language("en")
win.close()
