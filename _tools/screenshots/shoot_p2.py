"""Screenshots of moum player's P2 (import) screens in the offscreen Qt platform, light / dark x English /
Japanese: the import screen (reading, review - keep in place / copy and organise -, importing, finished,
nothing to import), the drop hint, File menu, the empty library, the song list with imported songs,
Edit properties for several songs, the garbled-tag repair (Edit properties and Fix garbled tags),
Settings › Library and Settings › moum deck.

Safety: MOUM_PLAYER_APP_DATA_DIR / MOUM_DECK_APP_DATA_DIR / MOUM_PLAYER_MUSIC_DIR point into a fresh temp
folder (never %APPDATA% or ~/Music); the deck DB is synthetic (mockdata + tests/synth.py) and the music
files are synthetic (tests/p2_helpers.py); NullOutput - no audio device; no network. Nothing outside the temp
folder and docs/screenshots/p2 is written.

    venv\\Scripts\\python _tools\\screenshots\\shoot_p2.py [--only name,name] [--combo light_en,...]
Output: docs/screenshots/p2/p2_{theme}_{lang}_{screen}.png
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
OUT = REPO / "docs" / "screenshots" / "p2"

ap = argparse.ArgumentParser()
ap.add_argument("--only", default="")
ap.add_argument("--combo", default="light_en,light_ja,dark_en,dark_ja")
ap.add_argument("--work", default="")
args = ap.parse_args()

work = Path(tempfile.mkdtemp(prefix="p2shoot_", dir=args.work or None))
player_dir, deck_dir, music, lib_dir = work / "player", work / "deck", work / "music", work / "Music" / "moum player"
for d in (player_dir, deck_dir, music):
    d.mkdir()
appdata = os.environ.get("APPDATA", "").lower()
assert not appdata or appdata not in str(work).lower(), "the temp folder must not be under %APPDATA%"
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(player_dir)
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(deck_dir)
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(lib_dir)
os.environ["PATH"] = ""                     # no ffmpeg from PATH: M4A files are "not imported (ffmpeg)"
(work / "screen.json").write_text('{"screens": [{"name": "s", "x": 0, "y": 0, "width": 2560, "height": 1600, '
                                  '"logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}', encoding="utf-8")
os.chdir(work)
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=screen.json"

sys.path[:0] = [str(REPO / "src"), str(REPO / "tests"), str(HERE)]
from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QFontDatabase, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import mockdata  # noqa: E402
from moum_player import ffmpeg_setup, paths  # noqa: E402
from moum_player.audio.devices import DeviceInfo  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library import deck_link, importer  # noqa: E402
from moum_player.library.player_db import PlayerDB  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import artwork_cache, i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402
from p2_helpers import make_song, sjis_as_latin1  # noqa: E402
from synth import make_deck_db, write_audio  # noqa: E402

assert str(paths.default_deck_db_path()).startswith(str(deck_dir))
assert str(paths.default_music_dir()).startswith(str(work))
ffmpeg_setup.locate = lambda: None          # the screens show "ffmpeg not found" whatever this machine has

app = QApplication([])
theme.load_fonts()
for _f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc", "meiryo.ttc", "meiryob.ttc"):
    if Path("C:/Windows/Fonts/" + _f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + _f)
OUT.mkdir(parents=True, exist_ok=True)
DB = paths.default_deck_db_path()
DEVICES = [DeviceInfo(0, "Speakers (Realtek)", "Windows WASAPI", 48000, 2)]
ONLY = {s for s in args.only.split(",") if s}
INCOMING = work / "Downloads" / "New music"


def build_data() -> None:
    tr_ = mockdata.tracks(str(music).replace("\\", "/"))
    make_deck_db(DB, tr_, mockdata.PLAYLISTS)
    alb = [("Harbor Nights", "Kaito Sora", ["Night Ferry", "Lantern Row", "Fog Bell", "Slow Current", "Last Light"]),
           ("Room Tone", "Ise & Moll", ["Dust", "Felt", "Corner"])]
    v = 0.05
    for album, artist, titles in alb:
        for i, t in enumerate(titles, 1):
            v += 0.01
            make_song(INCOMING / album / f"{i:02d} {t}.flac", t, artist, album, track=i, year=2025, value=v,
                      genre="Ambient")
    # garbled (Shift_JIS written into Latin-1 ID3 frames)
    make_song(INCOMING / "jp" / "track01.wav", sjis_as_latin1("夜明けの駅"), sjis_as_latin1("青木ミナ"),
              sjis_as_latin1("始発"), track=1, latin1=True, value=0.31)
    make_song(INCOMING / "jp" / "track02.wav", sjis_as_latin1("遠い灯り"), sjis_as_latin1("青木ミナ"),
              sjis_as_latin1("始発"), track=2, latin1=True, value=0.32)
    # the same song as one deck already has (same title / artist / album / length)
    h = tr_[0]
    p = INCOMING / "dupes" / "Harbour Lights.wav"
    p.parent.mkdir(parents=True, exist_ok=True)
    write_audio(p, int(h["duration_sec"] * 2000), 2000, channels=1, value=0.2, subtype="PCM_16")
    from mutagen import id3
    from mutagen.wave import WAVE

    f = WAVE(str(p))
    f.add_tags()
    f.tags.add(id3.TIT2(encoding=3, text=[h["title"]]))
    f.tags.add(id3.TPE1(encoding=3, text=[h["artist"]]))
    f.tags.add(id3.TALB(encoding=3, text=[h["album"]]))
    f.save()
    (INCOMING / "dupes" / "voice memo.m4a").write_bytes(b"\0\0\0\x18ftypM4A " + b"\0" * 64)
    (INCOMING / "dupes" / "demo.ogg").write_bytes(b"OggS" + b"\0" * 64)


def make_window(th: str, lang: str) -> MainWindow:
    artwork_cache.reset()
    s = Settings()
    s.set("theme", th)
    s.set("language", lang)
    s.set("output_device", {"name": "Speakers (Realtek)", "hostapi": "Windows WASAPI"})
    s.set("resume", False)
    s.set("import_mode", "link")
    s.save()
    i18n.set_language(lang)
    theme.apply(th)
    engine = PlayerEngine(output_factory=lambda: NullOutput(4000), threaded=False)
    win = MainWindow(s, engine, device_lister=lambda: list(DEVICES))
    win.resize(1440, 900)
    win.show()
    app.processEvents()
    return win


def settle(win=None) -> None:
    for _ in range(3):
        app.processEvents()
    artwork_cache.artwork_cache().wait_idle(3)
    app.processEvents()


def grab(win, popup=None) -> QImage:
    settle(win)
    QApplication.focusWidget() and QApplication.focusWidget().clearFocus()
    app.processEvents()
    img = win.grab().toImage()
    if popup is not None and popup.isVisible():
        pm = popup.grab().toImage()
        off = popup.mapToGlobal(QPoint(0, 0)) - win.mapToGlobal(QPoint(0, 0))
        p = QPainter(img)
        p.drawImage(off, pm)
        p.end()
    return img


def save(img: QImage, th: str, lang: str, name: str) -> None:
    path = OUT / f"p2_{th}_{lang}_{name}.png"
    img.save(str(path))
    print("saved", path.name)


def want(name: str) -> bool:
    return not ONLY or name in ONLY


def reset_player_db(win=None) -> None:
    db = PlayerDB()
    for t in ("library", "folders", "deck_pending", "tracks"):
        db.conn.execute(f"DELETE FROM {t}")
    db.close()
    c = __import__("sqlite3").connect(DB)
    c.execute("DELETE FROM library_sources")
    c.commit()
    c.close()
    if lib_dir.exists():
        shutil.rmtree(lib_dir)
    if win is not None:
        win._ov = {}
        win._own_changed()


def review_panel(win, mode="link"):
    """The import screen at its review step, with a real scan of INCOMING (synchronous, for the shot)."""
    from moum_player.library.importer import LibraryIndex

    panel = win.start_import([str(INCOMING)], start=False)
    panel.opts["mode"] = mode
    res = importer.scan([str(INCOMING)], types=list(win.settings.get("import_types")), ffmpeg=False,
                        index=LibraryIndex(win.import_index_entries()))
    panel.scan_res = res
    panel.step = "review"
    panel.rebuild()
    win.overlay._place()
    return panel


combos = [tuple(c.split("_")) for c in args.combo.split(",") if c]
build_data()
for th, lg in combos:
    reset_player_db()
    win = make_window(th, lg)
    win.set_view("songs")
    if want("menubar-File"):
        win.menubar.open_menu("File")
        m = win.menubar.menus["File"]
        save(grab(win, m), th, lg, "menubar-File")
        m.close()
    if want("drop-hint"):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(INCOMING))])
        win.dragEnterEvent(QDragEnterEvent(QPoint(700, 450), Qt.DropAction.CopyAction, mime,
                                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        save(grab(win), th, lg, "drop-hint")
        win._show_drop_hint(False)
    if want("import-scanning"):
        panel = win.start_import([str(INCOMING)], start=False)
        panel._on_progress("reading", 412, 1234, "07 Slow Current.flac")
        save(grab(win), th, lg, "import-scanning")
        panel.step = "failed"                # (no worker was started for the shot) - let it close
        win.close_overlay()
    if want("import-review"):
        review_panel(win, "link")
        save(grab(win), th, lg, "import-review")
        win.close_overlay()
    if want("import-review-copy"):
        review_panel(win, "copy")
        save(grab(win), th, lg, "import-review-copy")
        win.close_overlay()
    if want("import-running"):
        panel = review_panel(win, "copy")
        panel.step = "running"
        panel.rebuild()
        panel._on_progress("copying", 6, 11, "Kaito Sora / Harbor Nights / 03 Fog Bell.flac")
        win.overlay._place()
        save(grab(win), th, lg, "import-running")
        panel.step = "failed"
        win.close_overlay()
    if want("import-empty"):
        panel = win.start_import([str(INCOMING / "dupes" / "demo.ogg")], start=False)
        panel.scan_res = importer.scan([str(INCOMING / "dupes" / "demo.ogg")])
        panel.step = "empty"
        panel.rebuild()
        save(grab(win), th, lg, "import-empty")
        win.close_overlay()
    # a real import (keep in place) -> finished screen, songs in the list, settings
    panel = review_panel(win, "link")
    res = importer.run(panel.scan_res, "link", on_rows=win.store_import_rows)
    link = deck_link.register_folders(DB, res.folders)
    panel.run_res, panel.link = res, link
    panel.step = "done"
    win.import_finished(panel, res, link)
    panel.rebuild()
    win.overlay._place()
    if want("import-done"):
        save(grab(win), th, lg, "import-done")
    win.close_overlay()
    if want("songs-imported"):
        win.sort_key, win.sort_desc = "artist", False
        win.open_album("harbor nights")
        win.set_view("songs")
        win.search.setText("Kaito")
        win._search_timer.stop()
        win.refresh()
        save(grab(win), th, lg, "songs-imported")
        win.search.setText("")
        win.refresh()
    if want("edit-multi"):
        ts = [t for t in win.cache.tracks if t.own and t.album in ("Harbor Nights", "Room Tone")]
        win.edit_multi(ts)
        save(grab(win), th, lg, "edit-multi")
        win.close_overlay()
    if want("fix-garbled") or want("edit-garbled"):
        # songs whose garbled tags are still there: import the Japanese folder again without the repair
        reset_player_db(win)
        p2 = win.start_import([str(INCOMING / "jp")], start=False)
        p2.scan_res = importer.scan([str(INCOMING / "jp")])
        r2 = importer.run(p2.scan_res, "link", fix_garbled=False, on_rows=win.store_import_rows)
        win.import_finished(p2, r2, None)
        win.close_overlay()
        bad = [t for t, _fx in win.garbled_in(win.cache.tracks)]
        if want("edit-garbled") and bad:
            win.edit_track(bad[0])
            save(grab(win), th, lg, "edit-garbled")
            win.close_overlay()
        if want("fix-garbled") and bad:
            win.open_fix_garbled(bad)
            save(grab(win), th, lg, "fix-garbled")
            win.close_overlay()
        # back to the full import for the settings shots
        reset_player_db(win)
        panel = review_panel(win, "link")
        res = importer.run(panel.scan_res, "link", on_rows=win.store_import_rows)
        win.import_finished(panel, res, deck_link.register_folders(DB, res.folders))
        win.close_overlay()
    if want("settings-library"):
        win.settings.set("last_rescan", "2026-11-04T10:42")
        win.open_settings("library")
        save(grab(win), th, lg, "settings-library")
        win.close_overlay()
    if want("settings-deck"):
        db = win.pdb
        db.add_deck_pending([str(lib_dir)], "locked")
        win.open_settings("deck")
        save(grab(win), th, lg, "settings-deck")
        win.close_overlay()
        db.clear_deck_pending([str(lib_dir)])
    if want("empty-state"):
        reset_player_db()
        win.timer.stop()
        win.close()
        os.replace(DB, str(DB) + ".bak")
        make_deck_db(DB, [])
        win = make_window(th, lg)
        save(grab(win), th, lg, "empty-state")
    win.timer.stop()
    win.close()
    win.deleteLater()
    app.processEvents()
    if Path(str(DB) + ".bak").exists():
        os.replace(str(DB) + ".bak", DB)

artwork_cache.reset()
app.quit()
os.chdir(REPO)
shutil.rmtree(work, ignore_errors=True)
print("done")
