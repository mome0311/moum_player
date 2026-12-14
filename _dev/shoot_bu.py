r"""Brush-up A screenshots (sandbox copy in _dev/audit/sb, no network):  venv\Scripts\python.exe _dev\shoot_bu.py W H"""
import os, sys, time, socket
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SB = ROOT / "_dev" / "audit" / "sb"
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "player_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "library" / "Music")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
def _nonet(*a, **k): raise OSError("network disabled in audit")
socket.socket.connect = _nonet; socket.create_connection = _nonet; socket.getaddrinfo = _nonet
W, H = int(sys.argv[1]), int(sys.argv[2])
OUT = ROOT / "_dev" / "screens"; OUT.mkdir(exist_ok=True)
from PySide6.QtWidgets import QApplication
from conftest import register_cjk_fonts
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.settings import Settings
from moum_player.ui import theme, i18n, export_panel
from moum_player.ui.main_window import MainWindow
from moum_player.library.cache import album_key
app = QApplication.instance() or QApplication(sys.argv)
register_cjk_fonts(); theme.apply("light"); theme.set_zoom(100)
def pump(t=0.3):
    end = time.time() + t
    while time.time() < end:
        app.processEvents(); time.sleep(0.01)
def save(w, name):
    pump(0.3); p = OUT / f"BU_{name}_{W}x{H}.png"; w.grab().save(str(p)); print("shot", p.name)
s = Settings(); s.set("show_splash", False); s.set("theme", "light"); s.set("display_scale", 100)
s.set("export_last_run", {})
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.set_language("ja"); win.set_theme("light"); win.resize(W, H); win.show(); pump(0.6)
win.set_queue_open(False)
export_panel.mounted_drives = lambda: [{"id": "folder", "name": i18n.tr("Choose folder…"), "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": ""}]
# A4 sidebar
win.set_view("songs"); save(win, "A4_sidebar")
# A5 search box after a view switch
win.set_view("songs"); win.search.setText("a"); win._search_timer.stop(); win.set_view("albums"); save(win, "A5_search")
# A2 cover finder
win.set_view("albums"); win.open_find_covers(); pump(1.5); save(win, "A2_find_covers"); win.close_overlay()
# A3 edit / export
win.set_view("songs"); win.edit_track(win.cache.tracks[0]); save(win, "A3_edit_track"); win.close_overlay()
win.open_export(); pump(0.8); save(win, "A3_export"); win.close_overlay()
# A6 up next
win._play_from(win.current_tracks(), 0); pump(0.4); win.set_queue_open(True); save(win, "A6_up_next"); win.set_queue_open(False)
# A9 export again (a finished export into a sandbox folder)
out = SB / "export_again_target"; out.mkdir(exist_ok=True)
win.open_export(); p = win.overlay.panel
p.state.update(folder=str(out), verify=False, mode="mirror", layout="keep"); p.set_value("dest", "folder"); p.wait_plan(); p.start(); p.wait(); pump(1.5)
win.close_overlay(); win._sync_actions()
win.open_export_again(); p = win.overlay.panel; p.wait_plan(); pump(0.8); save(win, "A9_export_again"); win.close_overlay()
# A8 toast in the Settings window
win.open_settings("advanced"); sw = win._settings_win; sw.show(); pump(0.4)
win.show_toast(i18n.tr("Could not check for updates. Check your internet connection and try again."), 60000, dot="WARN")
win._mirror_toast(60000); pump(0.3); save(sw, "A8_settings_toast")
win.close_settings_window()
win.set_language("en"); win.close(); os._exit(0)
