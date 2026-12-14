r"""B7: Find missing covers when every album already has a cover (Japanese UI). SANDBOX ONLY (_dev/sandbox_b7/), no network.
    venv\Scripts\python.exe _dev\shot_b7_covered.py   ->  _dev/screens/B7_all_covered_ja.png"""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SB = ROOT / "_dev" / "sandbox_b7"
if SB.exists():
    shutil.rmtree(SB)
for d in ("app_data", "deck_data", "library"):
    (SB / d).mkdir(parents=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "app_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "library")
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ.pop("QT_QPA_PLATFORM", None)

from moum_player import paths  # noqa: E402


def inside(p) -> bool:
    return SB.resolve() in Path(p).resolve().parents


assert inside(paths.app_data_dir()) and inside(paths.deck_app_data_dir()) and inside(paths.default_music_dir())

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library import cover_fetch  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, online_tools, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402
from p2_helpers import make_song  # noqa: E402
from synth import make_deck_db  # noqa: E402

BARCODE = "4943674402915"
app = QApplication(sys.argv)               # before any QImage / QPainter / QFont


def art(c1, c2, text, size=600) -> bytes:
    img = QImage(size, size, QImage.Format.Format_RGB32)
    p = QPainter(img)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor(c1))
    g.setColorAt(1, QColor(c2))
    p.fillRect(0, 0, size, size, g)
    f = QFont("Segoe UI", size // 9)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(QRectF(0, 0, size, size), int(Qt.AlignmentFlag.AlignCenter), text)
    p.end()
    ba = QByteArray()
    b = QBuffer(ba)
    b.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(b, "JPEG")
    return bytes(ba)


ALBUMS = [("Charli xcx", "Sample Album A", "#7a8a9a", "#3a4a5a", "A"),        # has a (dull) cover already
          ("Charli xcx", "Sample Album B", "#5a7a4a", "#2a3a1a", "B"),
          ("Other Artist", "Sample Album C", "#8a5a2a", "#4a2a0a", "C")]      # has a cover already
tracks = []
for i, (artist, album, c1, c2, _k) in enumerate(ALBUMS):
    f = make_song(SB / "library" / artist / album / f"01 Song {i}.flac", f"Song {i}", artist, album, track=1)
    if c1:
        assert cover_fetch.embed_cover(f, art(c1, c2, "old", 300))
    if i == 0:
        from mutagen.flac import FLAC

        m = FLAC(str(f))
        m["barcode"] = BARCODE
        m.save()
    tracks.append({"rel_path": str(f), "title": f"Song {i}", "artist": artist, "album": album, "duration_sec": 1.0,
                   "track_number": 1, "file_format": "flac"})
make_deck_db(paths.default_deck_db_path(), tracks)


theme.load_fonts()
settings = Settings()
assert inside(settings.path)
settings.set("language", "ja")
settings.set("online_lookup", True)
settings.set("write_tags", False)
settings.save()
i18n.set_language("ja")
theme.apply(settings.get("theme"))
theme.install(app)
win = MainWindow(settings, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.resize(1200, 1040)
win.show()
for _ in range(20):
    app.processEvents()
online_tools.wait(win)
win.open_find_covers()
online_tools.wait(win)
panel = win.overlay.panel
import time

for _ in range(30):
    app.processEvents()
    time.sleep(0.03)
win.grab().save(str(ROOT / "_dev" / "screens" / "B7_all_covered_ja.png"))
print("rows:", [(r.need.name, r.need.has_cover) for r in panel.rows], "include:", panel.include.isChecked(),
      "save enabled:", panel.save_btn.isEnabled(), "status:", panel.bar.status.text())
win.close_overlay()
win.close()
