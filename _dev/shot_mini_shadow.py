r"""The mini player with its whole shadow, on a light and a dark backdrop (sandbox only).
Run:  venv\Scripts\python.exe _dev\shot_mini_shadow.py   ->  _dev/screens/MS_mini_shadow_{light,dark}.png"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SB = ROOT / "_dev" / "sandbox"
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "player_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "library" / "Music")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from conftest import register_cjk_fonts  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
register_cjk_fonts()
for name, bg in (("light", "#e9e4dc"), ("dark", "#3a3836")):
    tmp = ROOT / "_dev" / f"sandbox_ms_{name}.json"
    tmp.unlink(missing_ok=True)
    s = Settings(tmp)
    for k, v in (("theme", name), ("language", "ja"), ("show_splash", False)):
        s.set(k, v)
    theme.apply(name)
    win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
    win.set_language("ja")
    win.resize(1280, 800)
    win.show()
    app.processEvents()
    win.show_mini()
    app.processEvents()
    mp = win.mini
    shot = mp.grab().toImage()
    out = QImage(shot.size(), QImage.Format.Format_ARGB32_Premultiplied)
    out.setDevicePixelRatio(shot.devicePixelRatio())
    out.fill(QColor(bg))
    p = QPainter(out)
    p.drawImage(0, 0, shot)
    p.end()
    out.save(str(ROOT / "_dev" / "screens" / f"MS_mini_shadow_{name}.png"))
    win.show_full()
    win.quit_app()
    tmp.unlink(missing_ok=True)
