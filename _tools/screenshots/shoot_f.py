"""Screenshots of the Export library panel (task F): setup per destination type, running, done, deck-sync preview /
confirm / done. Dark theme, Japanese, offscreen. Safety: works on COPIES of _dev/sandbox (_dev/sandbox/f_run);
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
RUN = SB / "f_run"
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
          {"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": "Any folder"}]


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
    win.grab().save(str(OUT / f"F_{name}.png"))


p = open_panel()
p.state.update(dest="folder", folder=str(EXPORTS / "usb"))
p.set_value("format", "deck")
shot("01_deck_usb_setup")
p.state["incl"]["db"] = False
p.start()
p.show_step("running", 0.42)
p.state.update(phase_text="Copying music and artwork", count_text="4 of 10 files · 120 MB of 310 MB",
               left_text="1 min left", file="Artist \\ Album \\ 01 Title.flac")
p.rebuild()
shot("02_deck_usb_running")
p.state.update(step="setup")
p._cancel.clear()
p.rebuild()
p.start()
assert p.wait(60)
settle()
shot("03_deck_usb_done")
p.show_step("setup")
p.set_value("format", "deck_pc")
shot("04_deck_pc_preview")
p.start()
shot("05_deck_pc_confirm")
import moum_player.library.deck_sync as ds  # noqa: E402

orig = ds.apply
ds.apply = lambda plan, before_write=None, is_running=None: orig(plan, before_write, None)   # deck is not running here
p._run_deck_pc()
assert p.wait(60)
settle()
shot("06_deck_pc_done")
p.show_step("setup")
for fmt, nm in (("rekordbox", "07_rekordbox_setup"), ("traktor", "08_traktor_setup")):
    p.set_value("format", fmt)
    shot(nm)
p.set_value("format", "rekordbox")
p.start()
assert p.wait(60)
settle()
shot("09_rekordbox_done")
win.close()
print("done", sorted(x.name for x in OUT.glob("F_*.png")))
