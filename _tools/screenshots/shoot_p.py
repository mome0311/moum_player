"""Screenshots of Export > moum deck on this PC with a moved file and the new deck columns (task P).
Safety: works on COPIES of _dev/sandbox (_dev/sandbox/p_run); never %APPDATA%, never the real library.
Output: _dev/screens/P_*.png

    venv\\Scripts\\python _tools\\screenshots\\shoot_p.py
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SB = REPO / "_dev" / "sandbox"
RUN = SB / "p_run"
OUT = REPO / "_dev" / "screens"
shutil.rmtree(RUN, ignore_errors=True)
shutil.copytree(SB / "deck_data", RUN / "deck_data")
shutil.copytree(SB / "player_data", RUN / "player_data", ignore=shutil.ignore_patterns("artwork_cache"))
shutil.copytree(SB / "library", RUN / "library")                      # the files the deck rows point at are copied too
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
from moum_player.library.player_db import LibRow, Override  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

assert str(paths.app_data_dir()).startswith(str(RUN)) and str(paths.deck_app_data_dir()).startswith(str(RUN))

# the sandbox deck copy: a moum deck 4 library (the three columns), and deck's rel_paths pointed at the copied files
dbp = paths.default_deck_db_path()
con = sqlite3.connect(dbp)
with con:
    for col in ("album_artist", "label", "catalog_no"):
        con.execute(f"ALTER TABLE tracks ADD COLUMN {col} TEXT DEFAULT ''")
    old_root, new_root = str(SB / "library"), str(RUN / "library")
    con.execute("UPDATE tracks SET rel_path = ? || substr(rel_path, ?) WHERE rel_path LIKE ? || '%'",
                (new_root, len(old_root) + 1, old_root))
    con.execute("UPDATE scan_state SET rel_path = ? || substr(rel_path, ?) WHERE rel_path LIKE ? || '%'",
                (new_root, len(old_root) + 1, old_root))
    rows = con.execute("SELECT id, rel_path FROM tracks ORDER BY id").fetchall()
con.close()
real = [(i, r) for i, r in rows if os.path.isfile(r)]
assert len(real) >= 3, "the sandbox needs deck songs whose files exist"

app = QApplication([])
theme.load_fonts()
for f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc", "meiryo.ttc", "meiryob.ttc"):
    if Path("C:/Windows/Fonts/" + f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f)

s = Settings()
s.set("theme", "dark")
s.set("language", "en")
s.set("resume", False)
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
# 1. a song moved in moum player: the file now lives in another folder (recorded by player.db's relocate)
mid, mold = real[0]
mnew = RUN / "moved" / Path(mold).name
mnew.parent.mkdir(parents=True)
shutil.move(mold, mnew)
win.pdb.add_library([LibRow(path=mold, title="moved", added_at="2026-01-01T00:00:00")])
win.pdb.relocate([(mold, str(mnew))])
# 2. edits that travel into the new deck columns / tag columns
tr = [t for t in win.cache.tracks if not t.own and str(t.path) != mold][:2]
win.pdb.save_overrides([
    Override(path=str(tr[0].path), title=tr[0].title + " (edit)", album_artist="Various Artists",
             label="Tidal Records", catalog_no="TR-007"),
    Override(path=str(tr[1].path), genre="House", label="Lbl", catalog_no="CAT-1")])
win._ov = win.pdb.load_overrides()
win._apply_library()
settle()

SAMPLE = [{"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": "Any folder"}]


def open_panel():
    from moum_player.ui.export_ctx import build_context
    from moum_player.ui.export_panel import ExportPanel

    c = win.cache
    win.close_overlay()
    ctx = build_context(win)
    p = ExportPanel(SAMPLE, len(c.tracks), sum(t.duration for t in c.tracks),
                    [(q.name, len(c.playlist_tracks(q))) for q in win.playlists()], ctx=ctx)
    p.closed.connect(win.close_overlay)
    win._open_overlay(p, "Export library", bg="GROUND")
    return p


def shot(name):
    settle()
    win.overlay._place()
    settle()
    win.grab().save(str(OUT / f"P_{name}.png"))


p = open_panel()
p.set_value("format", "deck_pc")
sp = p.sync_plan()
assert sp.has_columns and len(sp.relinks) == 1, (sp.has_columns, sp.relinks, sp.relink_skipped)
shot("01_deck_pc_preview_relink_and_columns")
p.start()
shot("02_deck_pc_confirm")
import moum_player.library.deck_sync as ds  # noqa: E402

orig = ds.apply
ds.apply = lambda plan, before_write=None, is_running=None: orig(plan, before_write, None)   # deck is not running here
p._run_deck_pc()
assert p.wait(60)
settle()
shot("03_deck_pc_done")
c = sqlite3.connect(dbp)
print("moved row:", c.execute("SELECT rel_path FROM tracks WHERE id=?", (mid,)).fetchone())
print("columns:", c.execute("SELECT album_artist, label, catalog_no FROM tracks WHERE label<>''").fetchall())
c.close()
print("pending moves after:", win.pdb.pending_moves())
win.close()
print("done", sorted(x.name for x in OUT.glob("P_*.png")))
