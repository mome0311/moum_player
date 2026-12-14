"""Screenshots of moum player's U3 screens (Settings x 7, Export library shell x 3, mini player, splash, Install
ffmpeg, Third-party notices, the Help menu) in the offscreen Qt platform with the mock-up's sample library, plus
side-by-side comparisons with the mock-up's screenshots. `--dpr 1.25` / `--dpr 1.5` shoots a high-DPI set
(the offscreen screen's device pixel ratio; a stand-in for Windows' 125 % / 150 %, not a real monitor).

Safety: MOUM_PLAYER_APP_DATA_DIR / MOUM_DECK_APP_DATA_DIR point into a fresh temp folder (never %APPDATA%); the
deck DB is synthetic (_tools/screenshots/mockdata.py + tests/synth.py); NullOutput - no audio device; no network
(the ffmpeg screens are shown without downloading anything). Nothing outside the temp folder and
docs/screenshots/u3 is written.

    venv\\Scripts\\python _tools\\screenshots\\shoot_u3.py [--only name,name] [--combo light_en,...] [--dpr 1.5]
Output: docs/screenshots/u3/u3_{theme}_{lang}_{screen}[_x{dpr}].png and compare/cmp_... (left: mock-up, right:
moum player). Export: the DESTINATION cards use the mock-up's sample drives (MOUM_USB, Backup HDD) so the
screens can be compared; the app itself lists the computer's real drives.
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
OUT = REPO / "docs" / "screenshots" / "u3"
MOCK = REPO / "docs" / "screenshots" / "mock"

ap = argparse.ArgumentParser()
ap.add_argument("--only", default="")
ap.add_argument("--combo", default="light_en,light_ja,dark_en,dark_ja")
ap.add_argument("--work", default="")
ap.add_argument("--dpr", default="1")
ap.add_argument("--no-compare", action="store_true")
args = ap.parse_args()
DPR = float(args.dpr)
SUFFIX = "" if DPR == 1 else f"_x{args.dpr}"

work = Path(tempfile.mkdtemp(prefix="u3shoot_", dir=args.work or None))
player_dir, deck_dir, music = work / "player", work / "deck", work / "music"
for d in (player_dir, deck_dir, music):
    d.mkdir()
appdata = os.environ.get("APPDATA", "").lower()
assert not appdata or appdata not in str(work).lower(), "the temp folder must not be under %APPDATA%"
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(player_dir)
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(deck_dir)
os.environ["PATH"] = ""                     # no ffmpeg from PATH: the screens show "Not found"
w_, h_ = int(2560 * DPR), int(1600 * DPR)
(work / "screen.json").write_text('{"screens": [{"name": "s", "x": 0, "y": 0, "width": %d, "height": %d, '
                                  '"logicalDpi": 96, "logicalBaseDpi": 96, "dpr": %s}]}' % (w_, h_, args.dpr),
                                  encoding="utf-8")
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
from moum_player.library import models as lm  # noqa: E402
from moum_player.library.player_db import Override, PlayerDB  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import artwork_cache, i18n, theme  # noqa: E402
from moum_player.ui.i18n import tr  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402
from synth import make_deck_db, write_audio  # noqa: E402

assert str(paths.default_deck_db_path()).startswith(str(deck_dir))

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
ASRC = ["bandcamp", "cd", "beatport", "itunes", "bandcamp", "beatport", "cd", "other"]
BG = QColor("#e8e5e1")
SAMPLE_DRIVES = [  # the mock-up's DRIVES (sample values, for the comparison only)
    {"id": "usb", "name": "MOUM_USB", "kind": "USB drive", "fs": "exFAT", "cap": 64, "free": 21.4,
     "last": "Last export Oct 31 · DJ USB"},
    {"id": "hdd", "name": "Backup HDD", "kind": "External HDD", "fs": "NTFS", "cap": 2000, "free": 1240,
     "last": "Last export Oct 12 · Backup"},
    {"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 380,
     "last": "D:\\moum export"},
]


def build_db() -> None:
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
    db.save_overrides([Override(path=t["rel_path"], source=ASRC[i // 6]) for i, t in enumerate(tr_)])
    db.close()


def make_window(th: str, lang: str) -> MainWindow:
    artwork_cache.reset()
    s = Settings()
    s.set("theme", th)
    s.set("language", lang)
    s.set("output_device", {"name": "Speakers (Realtek)", "hostapi": "Windows WASAPI"})
    s.set("repeat", "all")
    s.set("volume", 0.72)
    s.set("resume", False)
    s.save()
    i18n.set_language(lang)
    theme.apply(th)
    engine = PlayerEngine(output_factory=lambda: NullOutput(4000), threaded=False)
    win = MainWindow(s, engine, device_lister=lambda: list(DEVICES))
    s.set("resume", True)                    # shown on in Settings (not used: the window is already built)
    win.resize(1440, 900)
    win.show()
    app.processEvents()
    return win


def mock_state(win: MainWindow) -> None:
    win.sort_key, win.sort_desc = "artist", False
    win.set_view("songs")
    tracks = win.songs_pane.tmodel.tracks
    by_id = {t.id: t for t in win.cache.tracks}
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


def settle(win=None) -> None:
    for _ in range(3):
        app.processEvents()
    artwork_cache.artwork_cache().wait_idle(3)
    app.processEvents()
    if win is not None:
        win.tick()
    app.processEvents()


def grab(win, popup=None) -> QImage:
    settle(win)
    img = win.grab().toImage()
    if popup is not None and popup.isVisible():
        app.processEvents()
        pm = popup.grab().toImage()
        off = popup.mapToGlobal(QPoint(0, 0)) - win.mapToGlobal(QPoint(0, 0))
        p = QPainter(img)
        p.drawImage(off, pm)
        p.end()
    return img


def on_canvas(window_img: QImage, margin_px: int, w: int, h: int, at=(48, 48)) -> QImage:
    """A frameless window (with its shadow margin) put on the mock-up's page colour, the panel at `at`."""
    d = window_img.devicePixelRatio()
    out = QImage(int(w * d), int(h * d), QImage.Format.Format_RGB32)
    out.setDevicePixelRatio(d)
    out.fill(BG)
    p = QPainter(out)
    p.drawImage(QPoint(at[0] - margin_px, at[1] - margin_px), window_img)
    p.end()
    return out


def save(img: QImage, th: str, lang: str, name: str, mock_name: str | None = None, mock_rect=QRect(48, 48, 1440, 900),
         prefix: str = "ui") -> None:
    path = OUT / f"u3_{th}_{lang}_{name}{SUFFIX}.png"
    img.save(str(path))
    print("saved", path.name)
    if args.no_compare or SUFFIX:
        return
    mock = MOCK / (f"{prefix}_{th}_{lang}_{mock_name or name}.png" if prefix == "ui" else f"{mock_name}.png")
    if not mock.exists():
        return
    m = QImage(str(mock)).copy(mock_rect)
    w, h = mock_rect.width(), mock_rect.height()
    out = QImage(w * 2 + 24, h + 40, QImage.Format.Format_RGB32)
    out.fill(BG)
    p = QPainter(out)
    p.drawImage(0, 40, m)
    mine = img.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation) \
        if (img.width(), img.height()) != (w, h) else img
    p.drawImage(w + 24, 40, mine)
    p.setFont(theme.font(18, 700, scaled=False))
    p.setPen(QColor("#141312"))
    p.drawText(8, 28, f"mock-up  {mock.stem}")
    p.drawText(w + 32, 28, f"moum player  u3_{th}_{lang}_{name}")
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
build_db()
SECTIONS = [("general", "settings-general"), ("library", "settings-library"), ("deck", "settings-deck"),
            ("playback", "settings-playback"), ("export", "settings-export"), ("keys", "settings-keys"),
            ("about", "settings-about")]
if SUFFIX:                                   # high DPI: a smaller set
    SECTIONS = [("general", "settings-general")]
for th, lg in combos:
    win = make_window(th, lg)
    mock_state(win)
    if SUFFIX and want("state-normal"):
        save(grab(win), th, lg, "state-normal")
    for sec, name in SECTIONS:
        if want(name):
            win.open_settings(sec)
            QApplication.focusWidget() and QApplication.focusWidget().clearFocus()
            save(grab(win), th, lg, name)
            win.close_overlay()
    if want("export-setup") or want("export-running") or want("export-done"):
        from moum_player.ui.export_panel import ExportPanel

        c = win.cache
        for step, name in (("setup", "export-setup"), ("running", "export-running"), ("done", "export-done")):
            if SUFFIX and step != "setup" or not want(name):
                continue
            panel = ExportPanel(SAMPLE_DRIVES, len(c.tracks), sum(t.duration for t in c.tracks),
                                [(p.name, len(c.playlist_tracks(p))) for p in win.playlists()])
            panel.closed.connect(win.close_overlay)
            win.close_overlay()
            win._open_overlay(panel, "Export library", bg="GROUND")
            if step == "running":
                t = win.cache.tracks[20]
                panel.state["file"] = f"{t.artist} \\ {t.album} \\ {t.track_number:02d} {t.title}.flac"
            panel.show_step(step, 0.42)
            win.overlay._place()
            save(grab(win), th, lg, name)
            win.close_overlay()
    if not SUFFIX and want("menubar-Help"):
        win.menubar.open_menu("Help")
        m = win.menubar.menus["Help"]
        save(grab(win, m), th, lg, "menubar-Help")
        m.close()
    if not SUFFIX and want("notices"):
        win.open_notices()
        save(grab(win), th, lg, "notices")
        win.close_overlay()
    if want("ffmpeg"):
        from moum_player.ui.ffmpeg_panel import FfmpegPanel

        steps = ("confirm",) if SUFFIX else ("confirm", "running", "done", "failed")
        win._unplayable_item = win.engine.queue.items[0]
        for step in steps:
            win.open_ffmpeg_install(retry=True)
            panel = win.overlay.panel
            assert isinstance(panel, FfmpegPanel)
            if step != "confirm":
                panel.step = step
                panel.error = "the download does not match its published checksum"
                panel.retry_title = "Tram Line 4"
                panel.rebuild()
                if step == "running":
                    panel._on_progress(42 * 1024 * 1024, 98 * 1024 * 1024)
            QApplication.focusWidget() and QApplication.focusWidget().clearFocus()
            save(grab(win), th, lg, f"ffmpeg-{step}")
            panel.step = "confirm"
            win.close_overlay()
    if want("state-unplayable"):
        win.show_unplayable(tr("“{name}” can’t be played. ffmpeg is needed for {ext} files.",
                               name="Tram Line 4.m4a", ext="m4a"), ffmpeg=True)
        save(grab(win), th, lg, "state-unplayable")
        win.toast.hide()
    if want("mini"):
        win.show_mini()
        mp = win.mini
        settle(win)
        img = mp.grab().toImage()
        from moum_player.ui.mini_player import M

        save(on_canvas(img, theme.px(M), 600, 320), th, lg, "mini", mock_rect=QRect(0, 0, 600, 320))
        mp.pin_btn.setChecked(False)
        settle(win)
        if not SUFFIX:
            save(on_canvas(mp.grab().toImage(), theme.px(M), 600, 320), th, lg, "mini-unpinned")
        mp.pin_btn.setChecked(True)
        win.show_full()
    if want("splash") and lg == "en":
        from moum_player.ui.splash import M as SM
        from moum_player.ui.splash import Splash

        n = len(win.cache.tracks)
        for pct, text, db in ((12, "Opening library", None), (55, f"Checking {n:,} files", lm.OK),
                              (100, "Ready", lm.OK)):
            if SUFFIX and pct != 55:
                continue
            sp = Splash()
            sp.step(text, pct / 100, db)
            sp.show()
            settle()
            img = sp.grab().toImage()
            sp.close()
            sp.deleteLater()
            save(on_canvas(img, theme.px(SM), 640, 420, at=(40, 40)), th, lg, f"splash-{pct}",
                 mock_name=f"splash_{th}_{pct}", mock_rect=QRect(40, 298, 640, 420), prefix="splash")
    close(win)

artwork_cache.reset()
app.quit()
os.chdir(REPO)
shutil.rmtree(work, ignore_errors=True)
print("done")
