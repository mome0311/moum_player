"""Screenshots of moum player (U1 screens) in the offscreen Qt platform, with the mock-up's own
sample library, plus side-by-side comparisons with the mock-up's screenshots.

Safety: MOUM_PLAYER_APP_DATA_DIR / MOUM_DECK_APP_DATA_DIR point into a fresh temp folder (never
%APPDATA%); the deck DB there is synthetic (_tools/screenshots/mockdata.py + tests/synth.py);
NullOutput - no audio device. Nothing outside the temp folder and docs/screenshots/u1 is written.

    venv\\Scripts\\python _tools\\screenshots\\shoot_u1.py [--only name,name] [--combo light_en,...] [--work DIR]
                                                  [--no-compare]
Output: docs/screenshots/u1/u1_{theme}_{lang}_{screen}.png and compare/cmp_{theme}_{lang}_{screen}.png
(left: mock-up, right: moum player).
"""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
OUT = REPO / "docs" / "screenshots" / "u1"
MOCK = REPO / "docs" / "screenshots" / "mock"

ap = argparse.ArgumentParser()
ap.add_argument("--only", default="")
ap.add_argument("--combo", default="light_en,light_ja,dark_en,dark_ja")
ap.add_argument("--work", default="")
ap.add_argument("--no-compare", action="store_true")
args = ap.parse_args()

work = Path(tempfile.mkdtemp(prefix="u1shoot_", dir=args.work or None))
player_dir, deck_dir, music = work / "player", work / "deck", work / "music"
for d in (player_dir, deck_dir, music):
    d.mkdir()
appdata = os.environ.get("APPDATA", "").lower()
assert not appdata or appdata not in str(work).lower(), "the temp folder must not be under %APPDATA%"
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(player_dir)
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(deck_dir)
# a big virtual screen, so popups are not pushed back into the default 800 x 800 one
# (the option is read relative to the working folder: a drive letter's ":" would split it)
(work / "screen.json").write_text('{"screens": [{"name": "s", "x": 0, "y": 0, "width": 2560, "height": 1600, '
                                  '"logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}', encoding="utf-8")
os.chdir(work)
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=screen.json"

sys.path[:0] = [str(REPO / "src"), str(REPO / "tests"), str(HERE)]
from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFontDatabase, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import mockdata  # noqa: E402
from moum_player import paths  # noqa: E402
from moum_player.audio.devices import DeviceInfo  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import artwork_cache, i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402
from synth import make_deck_db, write_audio  # noqa: E402

assert str(paths.default_deck_db_path()).startswith(str(deck_dir))
assert str(paths.settings_path()).startswith(str(player_dir))

app = QApplication([])
theme.load_fonts()
# the offscreen platform does not see Windows' system fonts: register the CJK fallbacks
for _f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc", "meiryo.ttc", "meiryob.ttc"):
    if Path("C:/Windows/Fonts/" + _f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + _f)
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "compare").mkdir(exist_ok=True)
DB = paths.default_deck_db_path()
DEVICES = [DeviceInfo(0, "Speakers (Realtek)", "Windows WASAPI", 48000, 2)]
ONLY = {s for s in args.only.split(",") if s}


def build_db(kind: str = "normal") -> None:
    for p in deck_dir.glob("*"):
        p.unlink()
    if kind == "missing":
        return
    if kind == "empty":
        make_deck_db(DB, [])
        return
    tr = mockdata.tracks(str(music).replace("\\", "/"))
    cur = tr[mockdata.CURRENT - 1]
    f = Path(cur["rel_path"])
    f.parent.mkdir(parents=True, exist_ok=True)
    write_audio(f.with_suffix(".wav"), int(cur["duration_sec"]) * 4000, 4000, channels=1, value=0.0,
                subtype="PCM_16")
    cur["rel_path"] = str(f.with_suffix(".wav")).replace("\\", "/")
    cur["file_format"] = "flac"
    make_deck_db(DB, tr, mockdata.PLAYLISTS)


def make_window(th: str, lang: str, **settings) -> MainWindow:
    artwork_cache.reset()
    s = Settings()
    s.set("theme", th)
    s.set("language", lang)
    s.set("output_device", {"name": "Speakers (Realtek)", "hostapi": "Windows WASAPI"})
    s.set("repeat", "all")
    s.set("volume", 0.72)
    for k, v in settings.items():
        s.set(k, v)
    s.save()
    i18n.set_language(lang)
    theme.apply(th)
    engine = PlayerEngine(output_factory=lambda: NullOutput(4000), threaded=False)
    win = MainWindow(s, engine, device_lister=lambda: list(DEVICES))
    win.resize(1440, 900)
    win.show()
    app.processEvents()
    return win


def mock_state(win: MainWindow, playing: bool = True) -> None:
    """The mock-up's default state: Glass Harbour playing at 2:22, Up next 5 songs, repeat all."""
    win.sort_key, win.sort_desc = "artist", False
    win.set_view("songs")
    tracks = win.songs_pane.tmodel.tracks
    if not tracks:
        return
    by_id = {t.id: t for t in win.cache.tracks}
    if playing:
        row = next(i for i, t in enumerate(tracks) if t.id == mockdata.CURRENT)
        win._play_from(tracks, row)
        win.engine.seek(mockdata.POSITION)
        win.tick()
    win.clear_up_next()
    for tid in mockdata.UP_NEXT:
        win._enqueue([by_id[tid]], next_up=False)
    win.songs_pane.select_track(mockdata.CURRENT)
    win.songs_pane.scrollToTop()
    win.tick()


def settle(win: MainWindow) -> None:
    for _ in range(3):
        app.processEvents()
    artwork_cache.artwork_cache().wait_idle(3)
    app.processEvents()
    win.tick()
    app.processEvents()


def grab(win: MainWindow, popup=None) -> QImage:
    settle(win)
    img = win.grab().toImage()
    if popup is not None and popup.isVisible():
        app.processEvents()
        pm = popup.grab()
        off = popup.mapToGlobal(QPoint(0, 0)) - win.mapToGlobal(QPoint(0, 0))
        p = QPainter(img)
        p.drawPixmap(off, pm)
        p.end()
    return img


def save(img: QImage, th: str, lang: str, name: str, mock_name: str | None = None) -> None:
    path = OUT / f"u1_{th}_{lang}_{name}.png"
    img.save(str(path))
    print("saved", path.name)
    if args.no_compare:
        return
    mock = MOCK / f"ui_{th}_{lang}_{mock_name or name}.png"
    if not mock.exists():
        return
    m = QImage(str(mock))
    m = m.copy(QRect(48, 48, 1440, 900))
    w, h = 1440, 900
    out = QImage(w * 2 + 24, h + 40, QImage.Format.Format_RGB32)
    out.fill(QColor("#e8e5e1"))
    p = QPainter(out)
    p.drawImage(0, 40, m)
    p.drawImage(w + 24, 40, img.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation) if img.width() != w else img)
    f = theme.font(18, 700, scaled=False)
    p.setFont(f)
    p.setPen(QColor("#141312"))
    p.drawText(8, 28, f"mock-up  ui_{th}_{lang}_{mock_name or name}")
    p.drawText(w + 32, 28, f"moum player  u1_{th}_{lang}_{name}")
    p.end()
    out.save(str(OUT / "compare" / f"cmp_{th}_{lang}_{name}.png"))


def want(name: str) -> bool:
    return not ONLY or name in ONLY


def close(win: MainWindow) -> None:
    win.timer.stop()
    win.close()
    win.deleteLater()
    app.processEvents()


combos = [tuple(c.split("_")) for c in args.combo.split(",") if c]
build_db("normal")
for th, lg in combos:
    win = make_window(th, lg)
    mock_state(win)
    if want("state-normal"):
        save(grab(win), th, lg, "state-normal")
    if want("columns-popover"):
        win._columns_menu()
        save(grab(win, win._open_popup), th, lg, "columns-popover")
        win._open_popup.close()
    for name in ("File", "Edit", "View", "Controls", "Help"):
        if want("menubar-" + name):
            win.menubar.open_menu(name)
            save(grab(win, win.menubar.menus[name]), th, lg, "menubar-" + name)
            win.menubar.menus[name].close()
            app.processEvents()
    if want("context-menu"):
        v = win.songs_pane
        r = v.tmodel.row_of(mockdata.CURRENT)
        v.scrollTo(v.tmodel.index(r))
        rect = v.visualRect(v.tmodel.index(r))
        v._menu(QPoint(rect.x() + 300, rect.center().y()))
        save(grab(win, v._open_menu), th, lg, "context-menu")
        v._open_menu.close()
    for view, mock_name in (("albums", "albums-grid"), ("artists", "artists"), ("playlists", "playlists")):
        if want(mock_name):
            win.set_view(view)
            save(grab(win), th, lg, mock_name)
    if want("albums-list"):
        win.set_view("albums")
        win.set_grid_mode("list")
        save(grab(win), th, lg, "albums-list")
        win.set_grid_mode("grid")
    if want("album-detail") or want("album-detail-menu"):
        win.set_view("albums")
        win.open_album("low tide sessions")
        win.album_pane.select_track(mockdata.CURRENT)
        if want("album-detail"):
            save(grab(win), th, lg, "album-detail")
        if want("album-detail-menu"):
            win._album_menu()
            save(grab(win, win._open_popup), th, lg, "album-detail-menu")
            win._open_popup.close()
    if want("playlist-songs"):
        win.open_playlist(1)
        save(grab(win), th, lg, "playlist-songs")
    if want("artist-filter"):
        win.set_view("artists")
        win.open_artist("Neon Tidal")
        save(grab(win), th, lg, "artist-filter")
    if want("search-noresults"):
        win.set_view("songs")
        win.search.setText("zzzz")
        win.refresh()
        save(grab(win), th, lg, "search-noresults")
        win.search.setText("")
        win.refresh()
    if want("search-hit"):
        win.set_view("songs")
        win.search.setText("harbour")
        win.refresh()
        save(grab(win), th, lg, "search-hit")
        win.search.setText("")
        win.refresh()
    if want("queue-hidden"):
        win.set_view("songs")
        win.set_queue_open(False)
        save(grab(win), th, lg, "queue-hidden")
        win.set_queue_open(True)
    if want("queue-empty"):
        win.set_view("songs")
        win.clear_up_next()
        save(grab(win), th, lg, "queue-empty")
    for z in (80, 125):
        if want(f"zoom{z}"):
            win.set_view("songs")
            mock_state(win, playing=False)
            win.set_zoom(z)
            save(grab(win), th, lg, f"zoom{z}")
            win.set_zoom(100)
    close(win)

if want("state-empty"):
    build_db("empty")
    for th, lg in combos:
        win = make_window(th, lg)
        save(grab(win), th, lg, "state-empty")
        close(win)
if want("state-noDb"):
    build_db("missing")
    for th, lg in combos:
        win = make_window(th, lg)
        save(grab(win), th, lg, "state-noDb")
        close(win)
if want("state-locked"):
    build_db("normal")
    holder = sqlite3.connect(DB, timeout=0)
    holder.execute("PRAGMA locking_mode=EXCLUSIVE")
    holder.execute("BEGIN EXCLUSIVE")
    from moum_player.library import deck_reader

    deck_reader.BUSY_TIMEOUT_SEC = 0.05
    for th, lg in combos:
        win = make_window(th, lg)
        save(grab(win), th, lg, "state-locked")
        close(win)
    holder.rollback()
    holder.close()

artwork_cache.reset()
app.quit()
os.chdir(REPO)
shutil.rmtree(work, ignore_errors=True)
print("done")
