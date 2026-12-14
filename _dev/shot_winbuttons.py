r"""The window buttons, normal vs maximised (restore glyph), enlarged.  ->  _dev/screens/WB_buttons.png"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(ROOT / "_dev" / "sandbox" / "player_data")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget  # noqa: E402

from moum_player.ui import theme  # noqa: E402
from moum_player.ui.widgets import WindowButton  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
theme.apply("dark")
shots = []
for maxed in (False, True):
    host = QWidget()
    host.setStyleSheet(f"background:{theme.qc('BG').name()};")
    lay = QHBoxLayout(host)
    for k in ("min", "max", "close"):
        lay.addWidget(WindowButton(k, host))
    host.show()
    if maxed:
        host.showMaximized()
    app.processEvents()
    img = host.grab(host.childrenRect().adjusted(-6, -6, 6, 6)).toImage()
    shots.append(img.scaled(img.width() * 4, img.height() * 4, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation))
    host.close()
out = QImage(max(s.width() for s in shots), sum(s.height() for s in shots) + 20, QImage.Format.Format_ARGB32)
out.fill(theme.qc("BG"))
p = QPainter(out)
y = 0
for s in shots:
    p.drawImage(0, y, s)
    y += s.height() + 20
p.end()
out.save(str(ROOT / "_dev" / "screens" / "WB_buttons.png"))
