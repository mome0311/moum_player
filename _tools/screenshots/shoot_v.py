"""Screenshots of Convert (task V): the Convert window (setup, progress, result) and the Settings > Library >
Convert rows, in a COPY of _dev/sandbox (_dev/sandbox/v_run; removed at the end).
Safety: never %APPDATA%, never the real library.  Output: _dev/screens/V_*.png

    venv\\Scripts\\python _tools\\screenshots\\shoot_v.py
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SB = REPO / "_dev" / "sandbox"
RUN = SB / "v_run"
OUT = REPO / "_dev" / "screens"
shutil.rmtree(RUN, ignore_errors=True)
shutil.copytree(SB / "deck_data", RUN / "deck_data")
shutil.copytree(SB / "player_data", RUN / "player_data", ignore=shutil.ignore_patterns("artwork_cache"))
shutil.copytree(SB / "library", RUN / "library")
OUT.mkdir(parents=True, exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(RUN / "player_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(RUN / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(RUN / "library" / "Music")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests")]

from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from moum_player import paths  # noqa: E402
from moum_player.audio.devices import DeviceInfo  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

assert str(paths.app_data_dir()).startswith(str(RUN)) and str(paths.deck_app_data_dir()).startswith(str(RUN))
app = QApplication([])
theme.load_fonts()
for f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc", "meiryo.ttc", "meiryob.ttc"):
    if Path("C:/Windows/Fonts/" + f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f)
s = Settings()
s.set("theme", "dark")
s.set("language", "en")
s.set("resume", False)
s.set("convert_backup_dir", str(RUN / "backup"))
s.save()
i18n.set_language("en")
theme.apply("dark")
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(4000), threaded=False),
                 device_lister=lambda: [DeviceInfo(0, "Speakers", "Windows WASAPI", 48000, 2)])
win.resize(1440, 900)
win.show()


def settle():
    for _ in range(4):
        app.processEvents()


settle()
pick = [t for t in win.cache.tracks if str(t.path).lower().endswith((".wav", ".flac", ".mp3"))
        and os.path.exists(t.path)][:9]
print("selected", len(pick), "(own:", sum(1 for t in pick if t.own), ")")
w = win.open_convert(pick)
settle()
w.resize(820, 700)
settle()
w.grab().save(str(OUT / "V_01_convert_setup.png"))

# the running look (a frame of the real thing: state and bar set by hand, the job is started afterwards)
w.state = "running"
w._set_controls_enabled(False)
w.start_btn.setEnabled(False)
w.cancel_btn.setText("Cancel")
w._progress("5/9")
settle()
w.grab().save(str(OUT / "V_02_convert_progress.png"))
w.state = "setup"
w._set_controls_enabled(True)
w.cancel_btn.setText("Close")
w._sync_start()

w.start()
w.job.thread.join(60)
win.wait_jobs()
settle()
w.grab().save(str(OUT / "V_03_convert_result.png"))

win.open_settings("library")
settle()
sw = win._settings_win
sp = sw.panel
sc = sp.scrolls["library"]
anchor = sp.controls.get("Convert format")
if anchor is not None:
    sc.verticalScrollBar().setValue(max(0, anchor.mapTo(sc.widget(), anchor.rect().topLeft()).y() - 120))
settle()
sw.grab().save(str(OUT / "V_04_settings_convert_rows.png"))
win.close()
shutil.rmtree(RUN, ignore_errors=True)
print("done")
