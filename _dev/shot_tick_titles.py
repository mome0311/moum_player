r"""_dev/screens/TT_settings_ja.png, TT_lookup_on_ja.png. Sandbox only (_dev/sandbox_tt), mocked candidates, no network."""
import os, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
SB = ROOT / "_dev" / "sandbox_tt"
for d in ("app", "deck", "music"):
    (SB / d).mkdir(parents=True, exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "app")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "music")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from PySide6.QtWidgets import QApplication
from conftest import register_cjk_fonts
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.library import album_lookup as al, cd_meta
from moum_player.settings import Settings
from moum_player.ui import i18n, online_tools, theme
from moum_player.ui.album_lookup_panel import AlbumLookupPanel
from moum_player.ui.main_window import MainWindow
import test_album_lookup as T

app = QApplication(sys.argv)
register_cjk_fonts()
s = Settings(); s.set("theme", "light"); s.set("lookup_tick_titles", True)
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.set_language("ja"); theme.apply("light")
win.resize(1920, 1080); win.show(); app.processEvents()
def pump():
    for _ in range(20):
        app.processEvents(); time.sleep(0.05)
# settings
win.open_settings("online"); pump()
sw = win._settings_win
sw.grab().save(str(ROOT / "_dev/screens/TT_settings_ja.png")); print("settings", sw.size())
win.close_settings_window(); pump()
# lookup
tracks = T.local_tracks(titles=T.FEAT, album="brat", artist="Charli xcx")
ctx = al.make_context("k", "brat", "Charli xcx", tracks, None, None, read=lambda p: {})
cand = al.Candidate(cd_meta.parse_full_release(T.release()), 100.0)
cand.confidence = "high"
panel = AlbumLookupPanel([("brat", "Charli xcx")], online=True, own_songs=0, tick_titles=True)
online_tools._open(win, panel, i18n.tr("Look up album info"))
panel.set_candidates([cand], ctx, "1件のリリースが見つかりました。")
pump()
panel.scroll.verticalScrollBar().setValue(panel.scroll.verticalScrollBar().maximum()); pump()
panel.grab().save(str(ROOT / "_dev/screens/TT_lookup_on_ja.png")); print("lookup", panel.size())
os._exit(0)
