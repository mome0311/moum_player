"""Screenshots of the Export library panel (task J): setup per destination type, running, done, deck-sync preview /
confirm / done. Dark theme, Japanese, offscreen. Safety: works on COPIES of _dev/sandbox (_dev/sandbox/j_run);
exports go to _dev/sandbox/exports; never %APPDATA%, never the real library. Output: _dev/screens/F_*.png

    venv\\Scripts\\python _tools\\screenshots\\shoot_f.py
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SB = REPO / "_dev" / "sandbox"
RUN = SB / "j_run"
OUT = REPO / "_dev" / "screens"
EXPORTS = SB / "exports"
for d in (RUN, EXPORTS):
    shutil.rmtree(d, ignore_errors=True)
shutil.copytree(SB / "deck_data", RUN / "deck_data")
shutil.copytree(SB / "player_data", RUN / "player_data", ignore=shutil.ignore_patterns("artwork_cache"))
OUT.mkdir(parents=True, exist_ok=True)
EXPORTS.mkdir(parents=True, exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(RUN / "player_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(RUN / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "library" / "Music")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(REPO / "src")]

from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from moum_player import paths  # noqa: E402
from moum_player.audio.devices import DeviceInfo  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library.player_db import Override  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

assert str(paths.app_data_dir()).startswith(str(RUN))
app = QApplication([])
theme.load_fonts()
for f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc", "meiryo.ttc", "meiryob.ttc"):
    if Path("C:/Windows/Fonts/" + f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f)

s = Settings()
s.set("theme", "dark")
s.set("language", "ja")
s.set("resume", False)
s.save()
i18n.set_language("ja")
theme.apply("dark")
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(4000), threaded=False),
                 device_lister=lambda: [DeviceInfo(0, "Speakers", "Windows WASAPI", 48000, 2)])
win.resize(1440, 900)
win.show()


def settle():
    for _ in range(4):
        app.processEvents()


settle()
# a few edits made in moum player, so "moum deck on this PC" has something to show
tr = [t for t in win.cache.tracks if not t.own][:4]
ovs = [Override(path=str(t.path), title=(t.title + " (edit)") if i % 2 == 0 else None,
                genre="House" if i % 2 else None, year=2020 if i == 2 else None, source="bandcamp")
       for i, t in enumerate(tr)]
win.pdb.save_overrides(ovs)
win._ov = win.pdb.load_overrides()
win._apply_library()
settle()
SAMPLE = [{"id": "usb", "name": "MOUM_USB", "kind": "USB drive", "fs": "exFAT", "cap": 64, "free": 21.4,
           "last": "Not exported yet"},
          {"id": "folder", "name": "Choose folder窶ｦ", "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": "Any folder"}]


def open_panel():
    from moum_player.ui.export_ctx import build_context
    from moum_player.ui.export_panel import ExportPanel

    c = win.cache
    win.close_overlay()
    ctx = build_context(win)
    ctx.choose_file = lambda fmt, cur: str(EXPORTS / ("rekordbox.xml" if fmt == "rekordbox" else "collection.nml"))
    p = ExportPanel(SAMPLE, len(c.tracks), sum(t.duration for t in c.tracks),
                    [(q.name, len(c.playlist_tracks(q))) for q in win.playlists()], ctx=ctx)
    p.closed.connect(win.close_overlay)
    win._open_overlay(p, "Export library", bg="GROUND")
    return p


def shot(name):
    settle()
    win.overlay._place()
    settle()
    win.grab().save(str(OUT / f"J_{name}.png"))


import threading  # noqa: E402

import moum_player.library.deck_sync as ds  # noqa: E402
import moum_player.library.export_deck_usb as usb  # noqa: E402

gate, real = threading.Event(), usb.plan


def slow(tracks, root, layout, mode, roots=None, progress=None, cancel=None):
    gate.wait(20)
    return real(tracks, root, layout, mode, roots, progress=progress, cancel=cancel)


usb.plan = slow
p = open_panel()
p.state.update(dest="folder", folder=str(EXPORTS / "usb"))
p.set_value("format", "deck")
p._on_plan_progress(p._plan_run[0], 3, 10) if p._plan_run else None
p._plan_run[3][:] = [3, len(p.chosen_tracks())]
p._on_plan_progress(p._plan_run[0], 3, 10)
shot("01_checking_files")
gate.set()
assert p.wait_plan(60)
settle()
shot("02_folder_not_drive_root_warning")
ds.deck_running = lambda *a, **k: True
p.start()
assert p.wait(60)
settle()
shot("03_deck_running_blocked")
win.close()
print("done", sorted(x.name for x in OUT.glob("J_*.png")))
