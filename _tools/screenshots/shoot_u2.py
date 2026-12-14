"""Screenshots of moum player's U2 screens (search, Up next, menus, Edit properties, player.db sources,
states, toasts) in the offscreen Qt platform with the mock-up's sample library, plus side-by-side
comparisons with the mock-up's screenshots.

Safety: MOUM_PLAYER_APP_DATA_DIR / MOUM_DECK_APP_DATA_DIR point into a fresh temp folder (never
%APPDATA%); the deck DB there is synthetic (_tools/screenshots/mockdata.py + tests/synth.py) and so is
the player.db (the mock-up's purchase sources); NullOutput - no audio device; nothing is saved from the
dialogs (they are closed with Cancel). Nothing outside the temp folder and docs/screenshots/u2 is written.

    venv\\Scripts\\python _tools\\screenshots\\shoot_u2.py [--only name,name] [--combo light_en,...] [--work DIR]
                                                  [--no-compare]
Output: docs/screenshots/u2/u2_{theme}_{lang}_{screen}.png and compare/cmp_{theme}_{lang}_{screen}.png
(left: mock-up, right: moum player; screens the mock-up does not have are saved without a comparison).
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
OUT = REPO / "docs" / "screenshots" / "u2"
MOCK = REPO / "docs" / "screenshots" / "mock"

ap = argparse.ArgumentParser()
ap.add_argument("--only", default="")
ap.add_argument("--combo", default="light_en,light_ja,dark_en,dark_ja")
ap.add_argument("--work", default="")
ap.add_argument("--no-compare", action="store_true")
args = ap.parse_args()

work = Path(tempfile.mkdtemp(prefix="u2shoot_", dir=args.work or None))
player_dir, deck_dir, music = work / "player", work / "deck", work / "music"
for d in (player_dir, deck_dir, music):
    d.mkdir()
appdata = os.environ.get("APPDATA", "").lower()
assert not appdata or appdata not in str(work).lower(), "the temp folder must not be under %APPDATA%"
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(player_dir)
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(deck_dir)
(work / "screen.json").write_text('{"screens": [{"name": "s", "x": 0, "y": 0, "width": 2560, "height": 1600, '
                                  '"logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}', encoding="utf-8")
os.chdir(work)
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=screen.json"

sys.path[:0] = [str(REPO / "src"), str(REPO / "tests"), str(HERE)]
from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFontDatabase, QImage, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import mockdata  # noqa: E402
from moum_player import paths  # noqa: E402
from moum_player.audio.devices import DeviceInfo  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library.player_db import Override, PlayerDB  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import artwork_cache, i18n, theme  # noqa: E402
from moum_player.ui.i18n import tr  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402
from synth import make_deck_db, write_audio  # noqa: E402

assert str(paths.default_deck_db_path()).startswith(str(deck_dir))
assert str(paths.settings_path()).startswith(str(player_dir))

app = QApplication([])
theme.load_fonts()
for _f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc", "meiryo.ttc", "meiryob.ttc"):
    if Path("C:/Windows/Fonts/" + _f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + _f)
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "compare").mkdir(exist_ok=True)
DB = paths.default_deck_db_path()
DEVICES = [DeviceInfo(0, "Speakers (Realtek)", "Windows WASAPI", 48000, 2)]
ONLY = {s for s in args.only.split(",") if s}
# the mock-up's ASRC: the purchase source of each album, in ALB order
ASRC = ["bandcamp", "cd", "beatport", "itunes", "bandcamp", "beatport", "cd", "other"]


def build_db(kind: str = "normal") -> None:
    for p in list(deck_dir.glob("*")) + list(player_dir.glob("player.db*")):
        p.unlink()
    if kind == "missing":
        return
    if kind == "empty":
        make_deck_db(DB, [])
        return
    tr_ = mockdata.tracks(str(music).replace("\\", "/"))
    cur = tr_[mockdata.CURRENT - 1]
    f = Path(cur["rel_path"])
    f.parent.mkdir(parents=True, exist_ok=True)
    write_audio(f.with_suffix(".wav"), int(cur["duration_sec"]) * 4000, 4000, channels=1, value=0.0,
                subtype="PCM_16")
    cur["rel_path"] = str(f.with_suffix(".wav")).replace("\\", "/")
    cur["file_format"] = "flac"
    make_deck_db(DB, tr_, mockdata.PLAYLISTS)
    db = PlayerDB()
    rows = []
    for i, t in enumerate(tr_):
        rows.append(Override(path=t["rel_path"], source=ASRC[i // 6]))
    db.save_overrides(rows)
    db.close()


def make_window(th: str, lang: str, **settings) -> MainWindow:
    artwork_cache.reset()
    s = Settings()
    s.set("theme", th)
    s.set("language", lang)
    s.set("output_device", {"name": "Speakers (Realtek)", "hostapi": "Windows WASAPI"})
    s.set("repeat", "all")
    s.set("volume", 0.72)
    s.set("columns", {"album": True, "bpm": True, "key": True, "src": False})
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
    path = OUT / f"u2_{th}_{lang}_{name}.png"
    img.save(str(path))
    print("saved", path.name)
    if args.no_compare:
        return
    mock = MOCK / f"ui_{th}_{lang}_{mock_name or name}.png"
    if not mock.exists():
        return
    m = QImage(str(mock)).copy(QRect(48, 48, 1440, 900))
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
    p.drawText(w + 32, 28, f"moum player  u2_{th}_{lang}_{name}")
    p.end()
    out.save(str(OUT / "compare" / f"cmp_{th}_{lang}_{name}.png"))


def want(name: str) -> bool:
    return not ONLY or name in ONLY


def close(win: MainWindow) -> None:
    win.timer.stop()
    win.close()
    win.deleteLater()
    app.processEvents()


def track(win, title):
    return next(t for t in win.cache.tracks if t.title == title)


combos = [tuple(c.split("_")) for c in args.combo.split(",") if c]
build_db("normal")
for th, lg in combos:
    win = make_window(th, lg)
    mock_state(win)
    if want("state-normal"):
        save(grab(win), th, lg, "state-normal")
    if want("source-filter"):
        win.open_source("bandcamp")
        win.songs_pane.select_track(mockdata.CURRENT)
        save(grab(win), th, lg, "source-filter")
        win.set_view("songs")
        win.songs_pane.select_track(mockdata.CURRENT)
        win.songs_pane.scrollToTop()
    if want("source-column"):                       # no mock-up: Columns > Source on
        win.set_column("src", True)
        save(grab(win), th, lg, "source-column")
        win.set_column("src", False)
    if want("context-menu"):
        v = win.songs_pane
        r = v.tmodel.row_of(mockdata.CURRENT)
        rect = v.visualRect(v.tmodel.index(3))      # the mock-up opens it over row 4 (list at the top)
        win._song_menu(v, [v.tmodel.tracks[r]], r, v.viewport().mapToGlobal(QPoint(rect.x() + 50, rect.center().y())))
        save(grab(win, v._open_menu), th, lg, "context-menu")
        v._open_menu.close()
        v.clearSelection()
        v.select_track(mockdata.CURRENT)
    if want("search-hit"):
        win.search.setText("harbour")
        win._search_timer.stop()
        win.refresh()
        save(grab(win), th, lg, "search-hit")
        win.search.setText("")
        win.refresh()
    if want("search-noresults"):
        win.search.setText("zzzz")
        win._search_timer.stop()
        win.refresh()
        save(grab(win), th, lg, "search-noresults")
        win.search.setText("")
        win.refresh()
    if want("edit-track"):
        win.songs_pane.scrollToTop()
        win.edit_track(track(win, "Glass Harbour"))
        win.overlay.panel.first_field().clearFocus()
        save(grab(win), th, lg, "edit-track")
        win.overlay.panel.cancel_btn.click()
    if want("edit-confirm"):                        # no mock-up: before writing tags into files
        win.edit_track(track(win, "Glass Harbour"))
        win.overlay.panel.tags.setChecked(True)
        win.overlay.panel.save_btn.click()
        save(grab(win), th, lg, "edit-confirm")
        win.close_overlay()
    if want("edit-album"):
        win.edit_album("low tide sessions")
        win.overlay.panel.first_field().clearFocus()
        save(grab(win), th, lg, "edit-album")
        win.overlay.panel.cancel_btn.click()
    if want("album-detail-menu"):
        win.set_view("albums")
        win.open_album("low tide sessions")
        win.album_pane.select_track(mockdata.CURRENT)
        win._album_menu()
        save(grab(win, win._open_popup), th, lg, "album-detail-menu")
        win._open_popup.close()
        win.set_view("songs")
        win.songs_pane.select_track(mockdata.CURRENT)
        win.songs_pane.scrollToTop()
    if want("state-unplayable"):
        win.show_unplayable(tr("“{name}” can’t be played. ffmpeg is needed for {ext} files.",
                               name="Tram Line 4.m4a", ext="m4a"), ffmpeg=True)
        save(grab(win), th, lg, "state-unplayable")
        win.toast.hide()
    if want("toast-removed"):                       # no mock-up: Remove from library + Undo
        n = 1
        win.toast.show_message(i18n.trn("Removed {n} song from the library. The file and moum deck are not changed.",
                                        "Removed {n} songs from the library. The files and moum deck are not changed.",
                                        n), 0, [("Undo", lambda: None, True)], "ACC", "removed")
        save(grab(win), th, lg, "toast-removed")
        win.toast.hide()
    if want("queue-drag"):                          # no mock-up: dragging Static Bloom below Closing
        ql = win.queue_panel.list
        vp = ql.viewport()
        r1, r3 = ql.visualRect(ql.qmodel.index(1)), ql.visualRect(ql.qmodel.index(3))
        QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(80, r1.center().y()))
        QTest.mouseMove(vp, QPoint(80, r1.center().y() + 20))
        QTest.mouseMove(vp, QPoint(80, r3.center().y()))
        save(grab(win), th, lg, "queue-drag")
        ql.drag_row = ql.drop_row = -1
        ql._press = None
        ql.viewport().update()
        ql.clearSelection()
        ql.setCurrentIndex(ql.qmodel.index(-1))
    if want("queue-hidden"):
        win.set_queue_open(False)
        save(grab(win), th, lg, "queue-hidden")
        win.set_queue_open(True)
    if want("queue-empty"):
        win.clear_up_next()
        save(grab(win), th, lg, "queue-empty")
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
