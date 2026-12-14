r"""FIX_cover_candidates_ja.png: Import CD window (Japanese) with the thumbnail row. Sandbox only (_dev/sandbox,
fake drive, a fetcher replaying the real candidate images saved by real_cover_check.py)."""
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
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import cd_import_window, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

OUT = ROOT / "_dev" / "screens"
REAL = OUT / "real_cands"
group_img = (REAL / "cand_0_group.jpg").read_bytes()
release_img = (REAL / "cand_1_release.jpg").read_bytes()
app = QApplication.instance() or QApplication(sys.argv)
register_cjk_fonts()
theme.apply("light")


class Replay(FakeFetcher):
    def get_json(self, url, params=None):
        if "itunes.apple.com" in url:
            return {"results": []}
        return super().get_json(url, params)

    def get_bytes(self, url):
        return group_img if "release-group" in url else release_img


toc = small_toc(6, secs=4)
data = release_json(cd_meta.disc_id(toc), toc, title="ブラット", artist="Charli xcx", n=1)
cd_import_window.FETCHER = lambda: Replay(data)
win = MainWindow(Settings(), PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.set_language("ja")
win.cd_backend = FakeBackend(toc)
win.resize(1280, 800)
win.show()
app.processEvents()
w = win.open_cd_import()
t0 = time.time()
while not (w.cover is not None and w.thumb_btns) and time.time() - t0 < 20:
    app.processEvents()
    time.sleep(0.02)
w.resize(900, 720)
app.processEvents()
w.grab().save(str(OUT / "FIX_cover_candidates_ja.png"))
print("candidates:", [c.kind for c in w.cands], "selected", w.cand_index)
w.close()
win.set_language("en")
win.close()
