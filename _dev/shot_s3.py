r"""Phase 3 (Settings > Export): screenshots + the real check (sandbox only; a fake USB drive and a fake eject).
Run:  venv\Scripts\python.exe _dev\shot_s3.py   ->  _dev/screens/S3_*.png, _dev/sandbox_export/backup/ (the export)"""
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SB = ROOT / "_dev" / "sandbox"
OUTDIR = ROOT / "_dev" / "sandbox_export"
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
shutil.rmtree(OUTDIR, ignore_errors=True)          # a fresh, small sandbox library of generated audio, all inside _dev/sandbox_export
(OUTDIR / "app").mkdir(parents=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(OUTDIR / "app" / "player_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(OUTDIR / "app" / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(OUTDIR / "app" / "Music")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from conftest import register_cjk_fonts  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import export_panel, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

OUT = ROOT / "_dev" / "screens"
app = QApplication.instance() or QApplication(sys.argv)
register_cjk_fonts()
theme.apply("light")
from moum_player import paths  # noqa: E402
from p2_helpers import make_song  # noqa: E402
from synth import make_deck_db  # noqa: E402

music = OUTDIR / "app" / "Music"
songs = [("A1", "Alb X", 1, "One"), ("A1", "Alb X", 2, "Two"), ("B2", "Second Album", 1, "Three"),
         ("B2", "Second Album", 2, "Four"), ("C3", "夜の曲", 1, "夜"), ("C3", "夜の曲", 2, "朝")]
files = [make_song(music / a / al / f"{n:02d} {t}.flac", t, a, al, track=n, value=0.04 + 0.02 * i, seconds=4.0)
         for i, (a, al, n, t) in enumerate(songs)]
paths.default_deck_db_path().parent.mkdir(parents=True, exist_ok=True)
make_deck_db(paths.default_deck_db_path(), [
    {"rel_path": str(f), "title": t, "artist": a, "album": al, "duration_sec": 4.0, "track_number": n, "file_format": "flac"}
    for f, (a, al, n, t) in zip(files, songs)], playlists=[("Warm-up", [2, 1])])

tmp_settings = ROOT / "_dev" / "sandbox_s3_settings.json"
tmp_settings.unlink(missing_ok=True)
s = Settings(tmp_settings)
s.set("theme", "light")
s.set("language", "ja")
s.set("show_splash", False)
s.set("export_default_dest", "usb")
s.set("export_default_purpose", "backup")
s.set("export_verify", True)
s.set("export_eject", True)

stick = OUTDIR / "STICK_fake"                      # a stand-in for a USB stick: a folder in _dev, never a real drive
stick.mkdir()
export_panel.mounted_drives = lambda: [
    {"id": str(stick), "name": "MOUM_USB", "kind": "Drive", "fs": "exFAT", "cap": 64.0, "free": 52.0, "last": "Not exported yet",
     "bus": "removable", "eject": True},
    {"id": "folder", "name": export_panel.tr("Choose folder…"), "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": "Any folder"}]
ejected = []
export_panel.eject_drive = lambda root: ejected.append(root) or False     # fake: records, never touches a drive
import moum_player.ui.export_ctx as ctxmod  # noqa: E402
ctxmod.eject_drive = export_panel.eject_drive

win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.set_language("ja")
win.resize(1920, 1080)
win.show()
app.processEvents()
time.sleep(0.3)
app.processEvents()

# 1. Settings > Export
win.open_settings("export")
sw = win._settings_win
sw.show()
app.processEvents()
time.sleep(0.2)
app.processEvents()
sw.grab().save(str(OUT / "S3_export_settings_ja.png"))
print("settings", sw.width(), sw.height())
win.close_settings_window()
app.processEvents()

# 2. the panel with the defaults preselected
win.open_export()
p = win.overlay.panel
p.wait_plan()
app.processEvents()
print("preselected:", p.state["dest"], p.state["preset"], p.state["verify"], p.state["eject"], p.can_export())
p.grab().save(str(OUT / "S3_export_panel_ja.png"))
print("panel", p.width(), p.height())
win.close_overlay()
app.processEvents()

# 3. the real check: Backup to a folder with verify on
s.set("export_default_dest", "folder")
win.open_export()
p = win.overlay.panel
p.state["folder"] = str(OUTDIR / "backup")
p.rebuild()
assert p.wait_plan(), "plan"
ok, why = p.can_export()
print("can_export", ok, why, "songs", p.song_count(), "purpose", p.state["preset"], "verify", p.state["verify"])
from moum_player.library import deck_sync  # noqa: E402

deck_sync.deck_running = lambda *a, **k: False      # the sandbox deck is not a process
p.start()
p.wait(120)
t0 = time.time()
while p.state["step"] != "done" and p.state["step"] != "error" and time.time() - t0 < 60:
    app.processEvents()
    time.sleep(0.05)
print("step", p.state["step"], p.state.get("error"))
res = p.state["result"]
print("copied", res.copied, "verified", res.verified, "retried", res.retried, "mismatched", res.mismatched,
      "failed", res.failed, "unchanged", res.unchanged, "ejected", res.ejected, "eject calls", ejected)
app.processEvents()
p.grab().save(str(OUT / "S3_export_verified_ja.png"))
print("verified panel", p.width(), p.height())
files = [f for f in (OUTDIR / "backup").rglob("*") if f.is_file()]
print("files in backup:", len(files), "audio:", sum(1 for f in files if f.suffix.lower() in (".flac", ".mp3", ".wav", ".m4a", ".aiff")))
win.close_overlay()
win.close()
