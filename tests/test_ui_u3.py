"""U3: Settings (7 sections, applied and saved at once, disabled items say why), Export library (shell only),
mini player, splash steps, Install ffmpeg (fake installer - no network), Resume where I left off, Help menu,
accessibility names. Offscreen Qt, synthetic data in tmp, NullOutput."""
import hashlib
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from conftest import register_cjk_fonts
from moum_player import ffmpeg_setup
from moum_player.audio.engine import PLAYING, STOPPED, PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.settings import Settings
from moum_player.ui import i18n, mini_player, theme
from moum_player.ui.main_window import MainWindow
from moum_player.ui.settings_panel import SECTIONS, SettingsPanel
from p2_helpers import deck_sources
from synth import make_deck_db, random_tracks, write_audio


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def lib(tmp_path, deck_db_path):
    music = tmp_path / "music_copy"
    music.mkdir()
    tracks = []
    for i in range(6):
        f = write_audio(music / f"{i}.wav", 8000 * 8, 8000, value=0.05, subtype="PCM_16")
        tracks.append({"rel_path": str(f), "title": f"Song {i}", "artist": "Alpha" if i < 3 else "Beta",
                       "album": "First Album" if i < 3 else "Second", "duration_sec": 8.0, "track_number": i % 3 + 1,
                       "year": 2020, "bpm": 120.0 + i, "musical_key": "8A", "genre": "House", "file_format": "wav"})
    tracks += random_tracks(20, root=str(music / "x"))
    make_deck_db(deck_db_path, tracks, [("Zed", [3, 1, 2])])
    return music


def build(qtbot, settings=None, startup=None):
    register_cjk_fonts()
    win = MainWindow(settings or Settings(), PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False),
                     device_lister=lambda: [], startup=startup)
    qtbot.addWidget(win)
    win.setMinimumSize(0, 0)
    win.resize(1440, 900)
    win.show()
    qtbot.waitExposed(win)
    QApplication.processEvents()
    return win


def panel(win) -> SettingsPanel:
    p = win.settings_panel()
    assert p is not None
    return p


# ---- Settings ---------------------------------------------------------------------------------------------------
def test_settings_opens_from_menu_shortcut_and_gear_and_lists_the_tabs(qtbot, lib):
    win = build(qtbot)
    win.actions_by_name["settings"].trigger()
    p = panel(win)
    assert [k for k, _l in SECTIONS] == ["general", "playback", "library", "import", "convert", "deck", "tags",
                                         "online", "export", "advanced"]
    sw = win._settings_win
    assert sw.isWindow() and sw.isVisible() and win.overlay is None        # a separate window, not an overlay
    for k, _l in SECTIONS:
        p.nav[k].click()
        assert p.section == k and p._rows[k], k
    p.show_section("keys")                                                  # Help › Keyboard shortcuts
    assert p.section == "advanced"
    p.done_btn.click()
    QApplication.processEvents()
    assert win._settings_win is None
    win.sidebar.settings_btn.click()
    assert win.settings_panel() is not None and win.settings_panel().section == "advanced"   # remembers the tab
    win.close_settings_window()
    assert win.actions_by_name["settings"].shortcut().toString() == "Ctrl+,"


def test_theme_language_size_apply_at_once_saved_and_settings_stays_open(qtbot, lib):
    win = build(qtbot)
    win.open_settings("general")
    panel(win).controls["Theme"].changed.emit("dark")
    qtbot.waitUntil(theme.is_dark)                                # applied once the control's handler is done
    assert Settings().get("theme") == "dark"
    p = panel(win)                                               # rebuilt with the shell, still open
    assert p.section == "general" and p.controls["Theme"].current == "dark"
    p.controls["Display size"].changed.emit("110")
    qtbot.waitUntil(lambda: theme.zoom_pct() == 110)
    assert theme.zoom_pct() == 110 and Settings().get("display_scale") == 110
    panel(win).controls["Language"].changed.emit("ja")
    qtbot.waitUntil(lambda: i18n.language() == "ja")
    assert i18n.language() == "ja" and Settings().get("language") == "ja"
    p = panel(win)
    assert p.nav["general"].text() == "一般"                                 # Y: tab labels are Japanese too
    assert p.note.text() == "変更はすぐに反映されます。"                       # hints are translated
    assert p.row("言語").label.text() == "言語"                              # labels are Japanese too
    assert "メニュー・ラベル・メッセージの言語" in p.row("言語").hint.text()
    panel(win).controls["Show splash screen"].setChecked(False)
    assert Settings().get("show_splash") is False


def test_items_moum_player_cannot_do_yet_are_disabled_with_a_reason(qtbot, lib):
    win = build(qtbot)
    win.open_settings("general")
    p = panel(win)
    assert p.controls["Open at sign-in"].isEnabled()                    # works now (fake backend in conftest)
    assert "tray" in p.controls["Close button"].disabled and p.controls["Close button"].current == "quit"   # no tray offscreen
    p.show_section("playback")
    from moum_player.audio.devices import exclusive_available
    assert p.controls["Exclusive mode"].isEnabled() == exclusive_available()   # works now on Windows (test_playback_settings)
    assert p.controls["Crossfade"].isEnabled() and not p.controls["Volume levelling"].disabled   # work now
    p.show_section("library")
    assert p.controls["Watch folders"].isEnabled()                        # works now
    for name in ("Add folder", "Rescan now", "Import iTunes"):               # P2: these work now
        assert p.controls[name].isEnabled(), name
    p.show_section("online")
    assert "Check for updates" not in p.controls                      # no automatic check (user request)
    assert p.controls["Open GitHub"].isEnabled()                      # opens the project page only
    p.show_section("export")
    assert p.controls["Export now"].isEnabled()                   # opens the shell
    for name in ("Default destination", "Default purpose", "Verify files after copying", "Eject when finished"):
        assert p.controls[name].isEnabled(), name                 # work now (test_export_settings)


def test_show_bpm_key_playlists_gapless_and_deck_refresh(qtbot, lib):
    win = build(qtbot)
    win.open_settings("deck")
    p = panel(win)
    label, dot, path = win.deck_status()
    assert label == "Connected" and dot == "ACC" and p.row("Connected") is not None
    p.controls["Show BPM and key"].setChecked(False)
    assert not win.songs_pane.cols["bpm"] and not win.songs_pane.cols["key"]
    assert win.cols["bpm"] and Settings().get("show_bpm_key") is False      # the Columns choice is kept
    p.controls["Show BPM and key"].setChecked(True)
    assert win.songs_pane.cols["bpm"]
    p.controls["Show deck playlists"].setChecked(False)
    assert all(r.isHidden() for r in win.sidebar.playlist_rows.values())    # deck's go; the PLAYLISTS heading stays
    assert win.sidebar.pl_header.isVisible() and win.sidebar.new_pl_row.isVisible()
    p.controls["Refresh when moum deck closes"].setChecked(False)
    assert Settings().get("deck_auto_refresh") is False
    p.show_section("playback")
    p = panel(win)
    default = win._prefetch_default
    p.controls["Gapless playback"].setChecked(False)
    assert win.engine.prefetch_sec == 0.0 and Settings().get("gapless") is False
    p.controls["Gapless playback"].setChecked(True)
    assert win.engine.prefetch_sec == default > 0


def test_refresh_now_reads_deck_again_and_never_writes_it(qtbot, lib, deck_db_path):
    before = sha(deck_db_path)
    win = build(qtbot)
    win.open_settings("deck")
    win._last_read = None
    panel(win).controls["Refresh now"].click()
    assert win._last_read is not None
    win.open_settings("library")
    assert win.library_folders() == [f for _k, f in deck_sources(deck_db_path)]     # deck's own list, only read
    win.close()
    assert sha(deck_db_path) == before


# ---- Export (shell) ----------------------------------------------------------------------------------------------
def test_export_panel_screens_and_real_export(qtbot, lib, deck_db_path, tmp_path, monkeypatch):
    from moum_player.library import deck_sync
    from moum_player.ui.export_panel import ExportPanel

    monkeypatch.setattr(deck_sync, "deck_running", lambda *a, **k: False)     # never look at the real machine's processes

    before = sha(deck_db_path)
    win = build(qtbot)
    win.actions_by_name["export"].trigger()
    p = win.overlay.panel
    assert isinstance(p, ExportPanel) and win.overlay.bg == "GROUND"
    assert p.state["format"] == "deck"
    p.state["dest"], p.state["folder"] = "folder", ""            # whatever drives this machine has
    p.rebuild()
    ok, why = p.can_export()
    assert not ok and p.export_btn is not None and not p.export_btn.isEnabled() and why   # no folder yet
    assert p.song_count() == len(win.cache.tracks)
    dest = tmp_path / "usb"
    p.state["folder"] = str(dest)
    p.rebuild()
    assert p.wait_plan()                                         # the files are checked on a worker thread
    assert p.can_export()[0] and p.export_btn.isEnabled()
    p.start()
    assert p.wait()
    qtbot.waitUntil(lambda: p.state["step"] == "done", timeout=10000)
    assert (dest / ".moum_deck" / "library.db").is_file() and p.state["result"].copied > 0
    p.show_step("setup")
    p.set_value("format", "rekordbox")
    assert p.can_export()[0]                                    # the file is asked for when Export is pressed
    p.set_value("format", "deck")
    p.set_value("preset", "backup")
    assert p.state["incl"]["db"] and p.state["mode"] == "mirror"
    p.show_step("running", 0.5)
    assert p.cancel_btn.text() == "Cancel export"
    p.show_step("done")
    assert p.done_btn is not None
    p.done_btn.click()
    assert win.overlay is None
    assert win.actions_by_name["export_again"].isEnabled()
    win.close()
    assert sha(deck_db_path) == before


# ---- mini player ------------------------------------------------------------------------------------------------
def test_mini_player_toggle_pin_and_controls(qtbot, lib):
    win = build(qtbot)
    v = win.songs_pane
    win._play_from(v.tmodel.tracks, 0)
    win.actions_by_name["mini"].trigger()
    mp = win.mini
    assert mp is not None and mp.isVisible() and not win.isVisible()
    assert mp.heading.lines()[0] == win.transport.now_title()
    assert mp.width() > theme.px(440) and mp.pinned
    mp.pin_btn.click()
    assert not mp.pinned and Settings().get("mini_pin") is False
    mp.play_btn.click()
    assert win.engine.state != PLAYING
    mp.play_btn.click()
    assert win.engine.state == PLAYING
    mp.volume_slider.setValue(30)
    assert abs(win.engine.volume - 0.3) < 1e-6 and win.volume_slider.value() == 30
    win.step_zoom(1)                                             # the display size applies to the mini player
    assert win.mini is not mp and win.mini.isVisible() and win.mini.width() == theme.px(440) + 2 * theme.px(mini_player.M_SIDE)
    win.mini.expand_btn.click()
    assert win.isVisible() and not win.mini.isVisible()
    win.toggle_mini()
    win.mini.close_btn.click()                                   # x = back to the full player (D15)
    assert win.isVisible() and not win.mini.isVisible()
    win.close()
    assert Settings().get("mini_pos") is not None


# ---- splash -----------------------------------------------------------------------------------------------------
def test_startup_steps_follow_the_real_work(qtbot, lib):
    from moum_player.library import models as lm
    from moum_player.ui.splash import Splash

    steps = []
    win = build(qtbot, startup=lambda t, f, db=None: steps.append((t, f, db)))
    names = [s[0] for s in steps]
    assert names[:2] == ["Opening library", "Reading moum deck database"]
    assert f"Checking {len(win.cache.tracks):,} files" in names and "Loading artwork" in names
    assert [f for _t, f, _d in steps] == sorted(f for _t, f, _d in steps)
    assert any(d == lm.OK for _t, _f, d in steps)
    sp = Splash()
    qtbot.addWidget(sp)
    sp.step("Checking 26 files", 0.55, lm.OK)
    assert sp.step_label.text() == "Checking 26 files…" and sp.pct_label.text() == "55%"
    assert sp.db_label.text() == "MOUM DECK DB · CONNECTED" and sp.bar.frac == 0.55
    sp.step("Ready", 1.0)
    assert sp.step_label.text() == "Ready" and sp.width() == theme.px(560) + 2 * theme.px(56)


def test_no_splash_setting_is_saved(qtbot, lib):
    s = Settings()
    s.set("show_splash", False)
    s.save()
    assert Settings().get("show_splash") is False


# ---- Resume where I left off ------------------------------------------------------------------------------------------
def test_resume_restores_song_position_and_up_next(qtbot, lib):
    win = build(qtbot)
    v = win.songs_pane
    tracks = list(v.tmodel.tracks)
    win._play_from(tracks, 2)
    win.engine.seek(3.0)
    win._enqueue([tracks[4], tracks[5]], next_up=False)
    title = win.transport.now_title()
    win.close()
    win2 = build(qtbot)
    assert win2.engine.state == STOPPED and win2._resume is not None
    assert win2.transport.now_title() == title                       # shown, not playing
    assert abs(win2._resume[1] - 3.0) < 0.3 and win2.pos_label.text() == "0:03"
    assert [e.title for e in win2._explicit] == [tracks[4].display_title, tracks[5].display_title]
    win2.toggle_play()
    assert win2.engine.state == PLAYING and win2.engine.position() >= 2.5
    win2.close()
    s = Settings()
    s.set("resume", False)
    s.save()
    win3 = build(qtbot)
    assert win3._resume is None and win3.now_info() is None


# ---- Install ffmpeg (fake installer: no network) ----------------------------------------------------------------------
def _fake_installer(result=None, error=None, block=None):
    def run(progress=None, cancel=None):
        for i in range(5):
            if block is not None:
                block.wait(2)
            if cancel is not None and cancel():
                raise ffmpeg_setup.Cancelled("cancelled")
            progress(i * 1000, 4000)
            time.sleep(0.01)
        if error:
            raise ffmpeg_setup.InstallError(error)
        return result or "C:/fake/ffmpeg.exe"
    return run


def test_ffmpeg_install_success_offers_the_song_again(qtbot, lib, monkeypatch):
    monkeypatch.setattr(ffmpeg_setup, "can_install", lambda: True)
    win = build(qtbot)
    v = win.songs_pane
    win._play_from(v.tmodel.tracks, 0)
    win._on_event(("error", "no_decoder", v.tmodel.tracks[1].display_title, "ffmpeg is not installed"))
    assert win._unplayable_item is not None and win.toast.button("Install ffmpeg") is not None
    item = win._unplayable_item
    win.open_ffmpeg_install(retry=True, installer=_fake_installer())
    p = win.overlay.panel
    from PySide6.QtWidgets import QLabel

    shown = " ".join(w.text() for w in p.findChildren(QLabel))
    assert ffmpeg_setup.WIN_ZIP_URL in shown and "GPL" in shown and str(ffmpeg_setup.managed_dir()) in shown
    p.buttons["Install"].click()
    assert p.busy()
    qtbot.waitUntil(lambda: p.step == "done", timeout=5000)
    play = next(b for n, b in p.buttons.items() if n.startswith("Play"))
    play.click()
    assert win.overlay is None and win.engine.queue.current is item


def test_ffmpeg_install_failure_and_cancel(qtbot, lib, monkeypatch):
    import threading

    monkeypatch.setattr(ffmpeg_setup, "can_install", lambda: True)
    win = build(qtbot)
    win.open_ffmpeg_install(installer=_fake_installer(error="the download does not match its published checksum"))
    p = win.overlay.panel
    p.start()
    qtbot.waitUntil(lambda: p.step == "failed", timeout=5000)
    assert "checksum" in p.error and "Try again" in p.buttons
    p.buttons["Close"].click()
    assert win.overlay is None
    gate = threading.Event()
    win.open_ffmpeg_install(installer=_fake_installer(block=gate))
    p = win.overlay.panel
    p.start()
    win.close_overlay()                          # Esc / outside while downloading = Cancel, the panel stays
    assert win.overlay is not None
    gate.set()
    qtbot.waitUntil(lambda: p.step == "failed", timeout=5000)
    assert p.error == "cancelled"
    win.close_overlay()
    assert win.overlay is None


def test_settings_ffmpeg_row_follows_the_lookup(qtbot, lib, monkeypatch):
    monkeypatch.setenv("PATH", "")
    ffmpeg_setup.invalidate()
    win = build(qtbot)
    win.open_settings("convert")
    p = panel(win)
    assert "Install ffmpeg" in p.controls and p.row("ffmpeg").hint.text().startswith("Not found")
    deck = ffmpeg_setup.deck_dir()
    deck.mkdir(parents=True)
    (deck / "ffmpeg.exe").write_bytes(b"x")
    (deck / "ffmpeg").write_bytes(b"x")
    ffmpeg_setup.invalidate()
    p.show_section("convert")
    assert "Install ffmpeg" not in p.controls and "moum deck installed" in p.row("ffmpeg").hint.text()
    ffmpeg_setup.invalidate()


# ---- Help menu, copy, accessibility ------------------------------------------------------------------------------------
def test_help_menu_items(qtbot, lib):
    from moum_player.ui.notices_panel import NoticesPanel

    win = build(qtbot)
    A = win.actions_by_name
    assert all(A[k].isEnabled() for k in ("keys", "notices", "about"))
    A["keys"].trigger()
    assert panel(win).section == "advanced" and win._settings_win.isVisible()   # Keyboard / About live in Advanced
    A["about"].trigger()                                       # the same window, not a second one
    sw = win._settings_win
    assert sw is not None and panel(win).section == "advanced"
    panel(win).controls["Third-party notices"].click()
    p = win.overlay.panel
    assert isinstance(p, NoticesPanel) and "Inter Tight" in p.text.text()
    p.done_btn.click()
    assert win._settings_win is sw and panel(win).section == "advanced"       # back to where it was opened from
    win.close_settings_window()
    A["notices"].trigger()
    assert isinstance(win.overlay.panel, NoticesPanel)
    win.overlay.panel.done_btn.click()
    assert win.overlay is None


def test_copy_selection(qtbot, lib):
    win = build(qtbot)
    v = win.songs_pane
    v.select_track(v.tmodel.tracks[0].id)
    v.selectionModel().select(v.currentIndex(), v.selectionModel().SelectionFlag.ClearAndSelect)
    win.copy_selection()
    t = v.tmodel.tracks[0]
    assert QApplication.clipboard().text() == f"{t.artist} – {t.display_title}"


def test_settings_controls_have_accessible_names_and_keyboard(qtbot, lib):
    win = build(qtbot)
    win.open_settings("general")
    p = panel(win)
    for name, c in p.controls.items():
        assert c.accessibleName(), name
    seg = p.controls["Theme"]
    seg.setFocus(Qt.FocusReason.TabFocusReason)
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent

    # the Settings window is a window of its own (not always the "active" one offscreen): hand the key over
    seg.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
    assert not theme.is_dark()                                   # the shell is rebuilt after the key, not inside it
    qtbot.waitUntil(theme.is_dark)
    assert all(r.accessibleName() for r in panel(win).rows)


def test_settings_library_section_fast_with_20k_songs(qtbot, deck_db_path):
    make_deck_db(deck_db_path, random_tracks(20000))
    win = build(qtbot)
    t0 = time.perf_counter()
    win.open_settings("library")
    QApplication.processEvents()
    assert time.perf_counter() - t0 < 1.5
