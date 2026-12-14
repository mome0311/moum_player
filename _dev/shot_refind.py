r"""Screenshot of "Find missing covers" with "Include albums that already have a cover" (Japanese UI), SANDBOX ONLY:
everything (app data, deck data, music, the albums' files) lives in _dev/sandbox_bc/. The network is MOCKED: the
candidate pictures are drawn here (iTunes / Deezer by barcode, Deezer by name, Cover Art Archive), nothing is fetched.
    venv\Scripts\python.exe _dev\shot_refind.py   ->  _dev/screens/BC_refind_ja.png"""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SB = ROOT / "_dev" / "sandbox_bc"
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
          ("Charli xcx", "Sample Album B", None, None, "B"),                  # no cover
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


class Mock:
    """Answers like iTunes / Deezer / MusicBrainz would, with drawn pictures."""

    def get_json(self, url, params=None):
        if "itunes.apple.com/lookup" in url:
            return {"results": [{"wrapperType": "collection", "collectionName": "Sample Album A", "artistName": "Charli xcx",
                                 "artworkUrl100": "https://mock/upc/100x100bb.jpg", "releaseDate": "2025-01-01"}]}
        if "itunes.apple.com/search" in url:
            name = (params or {}).get("term", "").split(" ", 2)[-1]
            k = name[-1].lower()
            return {"results": [{"collectionName": name, "artistName": "x", "artworkUrl100": f"https://mock/it{k}/100x100bb.jpg"}]}
        if "api.deezer.com/album/upc:" in url:
            return {"error": {"code": 800}}
        if "api.deezer.com/search/album" in url:
            q = (params or {}).get("q", "")
            name = q.split('album:"')[-1].rstrip('"')
            k = name[-1].lower()
            return {"data": [{"id": 1, "title": name, "artist": {"name": "Charli xcx" if "Charli" in q else "Other Artist"},
                              "cover_medium": f"https://dz/{k}/250x250.jpg", "cover_xl": f"https://dz/{k}/1000x1000.jpg"}]}
        return {"releases": []}

    def get_bytes(self, url):
        if "/upc/" in url:
            return art("#ff4fa3", "#8a1c5e", "A  (UPC)")
        if "mock/it" in url:
            return art("#2aa198", "#0b4f4a", "iTunes " + url.split("/it")[1][0].upper())
        if "dz/" in url:
            return art("#7b3fe4", "#2c1272", "Deezer " + url.split("dz/")[1][0].upper())
        raise LookupError(url)


online_tools.FETCHER = lambda: Mock()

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
panel.include.setChecked(True)
panel.bar.btn.click()
online_tools.wait(win)
for _ in range(30):
    app.processEvents()
    import time

    time.sleep(0.03)
win.grab().save(str(ROOT / "_dev" / "screens" / "BC_refind_ja.png"))
print("rows:", [(r.need.name, r.need.has_cover, [t.cand.kind for t in r.thumbs], r.choice() is not None) for r in panel.rows])
win.close_overlay()
win.close()
