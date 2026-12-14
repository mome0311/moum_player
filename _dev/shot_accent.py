r"""Accent screenshots (sandbox only).  Run: venv\Scripts\python.exe _dev\shot_accent.py [before]
'before' re-creates the old bug (a loop band painted with setAlphaF on the shared cached colour)."""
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
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

before = "before" in sys.argv
OUT = ROOT / "_dev" / "screens"
app = QApplication.instance() or QApplication(sys.argv)
register_cjk_fonts()
for name in ("light", "dark"):
    theme.apply(name)
    theme.install(app)
    win = MainWindow(Settings(), PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
    win.set_language("ja")
    win.resize(1920, 1080)
    win.show()
    app.processEvents()
    sl = win.seek_slider
    sl.set_marks([(10.0, "#ff0000", "A")], [(5.0, 20.0)])
    sl.set_mark_length(100.0)
    if before:
        c = theme.qc("ACC")
        c.setAlphaF(0.45)           # what the old paintEvent did to the shared colour
        theme._qcolors[("ACC", None)] = c
    sl.grab()
    win.repaint()
    app.processEvents()
    tag = "before" if before else "after"
    win.grab().save(str(OUT / f"AC_{tag}_ja_{name}.png"))
    win.close()
