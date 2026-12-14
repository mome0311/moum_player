"""Settings > Playback: Exclusive mode, Crossfade, Volume levelling are wired to the settings file and the engine,
the exclusive fallback toast, the levelling tooltip. Offscreen Qt, NullOutput, synthetic data in tmp."""
import pytest
from PySide6.QtWidgets import QApplication

from moum_player.audio import levelling as lv
from moum_player.audio.devices import DeviceInfo
from moum_player.settings import Settings
from moum_player.audio import devices
from moum_player.ui import i18n, main_window
from test_ui_u3 import build, lib, panel  # noqa: F401 - the fixtures and helpers of the Settings tests


def open_playback(win):
    win.open_settings("playback")
    QApplication.processEvents()
    return panel(win)


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(devices, "exclusive_available", lambda: True)


def test_exclusive_toggle_saves_and_reopens_the_engine(qtbot, lib, windows):
    win = build(qtbot)
    p = open_playback(win)
    assert p.controls["Exclusive mode"].isEnabled() and not p.controls["Exclusive mode"].isChecked()
    calls = []
    win.engine.set_exclusive = lambda on: calls.append(on)
    p.controls["Exclusive mode"].setChecked(True)
    assert calls == [True] and Settings().get("exclusive_mode") is True
    assert win.settings.get("exclusive_mode") is True


def test_exclusive_row_explains_when_the_output_has_no_wasapi_device(qtbot, lib, windows):
    win = build(qtbot)
    win.settings.set("exclusive_mode", True)
    p = open_playback(win)
    assert win.exclusive_state() == ("no_wasapi", "")
    assert "no WASAPI device" in p.row("Exclusive mode").hint.text()


def test_exclusive_row_finds_the_wasapi_twin_of_the_chosen_device(qtbot, lib, windows):
    win = build(qtbot)
    win.device_lister = lambda: [DeviceInfo(1, "Speakers (Realtek High Definition Audio)", "MME", 48000.0, 2),
                                 DeviceInfo(2, "Speakers (Realtek High Definition Audio)", "Windows WASAPI", 48000.0, 2)]
    win.settings.set("exclusive_mode", True)
    win.engine.device = ("Speakers (Realtek High Definition Audio)", "MME")
    state, label = win.exclusive_state()
    assert state == "ok" and "WASAPI" in label


def test_exclusive_fallback_event_shows_a_toast_and_a_note(qtbot, lib, windows):
    win = build(qtbot)
    win.settings.set("exclusive_mode", True)
    win.device_lister = lambda: [DeviceInfo(2, "Speakers", "Windows WASAPI", 48000.0, 2)]
    win._on_event(("exclusive_fallback", "failed: Device unavailable"))
    assert "shared mode" in win._toast_src
    assert win.exclusive_state()[0] == "fallback"
    p = open_playback(win)
    assert "shared mode is in use" in p.row("Exclusive mode").hint.text()
    p.controls["Exclusive mode"].setChecked(False)
    win._exclusive_note = ""
    assert win.exclusive_state()[0] == "off"


def test_exclusive_fallback_toast_is_japanese(qtbot, lib, windows):
    win = build(qtbot)
    win.set_language("ja")
    win._on_event(("exclusive_fallback", "failed"))
    assert win._toast_src == "排他モードで開けなかったため、共有モードで再生しています。"


def test_exclusive_is_disabled_with_a_reason_off_windows(qtbot, lib, monkeypatch):
    monkeypatch.setattr(devices, "exclusive_available", lambda: False)
    win = build(qtbot)
    p = open_playback(win)
    t = p.controls["Exclusive mode"]
    assert not t.isEnabled() and "Windows only" in t.toolTip()
    win.set_setting("exclusive_mode", True)                      # a stale value is never applied
    assert win.engine.exclusive is False


def test_crossfade_slider_sets_the_engine_and_the_file(qtbot, lib):
    win = build(qtbot)
    p = open_playback(win)
    xf = p.controls["Crossfade"]
    assert xf.val.text() == "Off" and xf.isEnabled()
    xf.slider.setValue(5)
    assert win.engine.crossfade_sec == 5 and Settings().get("crossfade_sec") == 5 and xf.val.text() == "5 s"
    xf.slider.setValue(0)
    assert win.engine.crossfade_sec == 0 and Settings().get("crossfade_sec") == 0
    assert "not consecutive tracks of one album" in p.row("Crossfade").hint.text()


def test_crossfade_and_levelling_come_back_from_the_file(qtbot, lib):
    s = Settings()
    s.set("crossfade_sec", 7)
    s.set("volume_levelling", "album")
    s.save()
    win = build(qtbot)
    assert win.engine.crossfade_sec == 7 and win.engine.levelling == "album"
    p = open_playback(win)
    assert p.controls["Crossfade"].slider.value() == 7 and p.controls["Volume levelling"].current == "album"


def test_levelling_choice_applies_at_once_and_is_saved(qtbot, lib):
    win = build(qtbot)
    p = open_playback(win)
    seg = p.controls["Volume levelling"]
    assert seg.current == "off" and not seg.disabled
    seg.changed.emit("track")
    assert win.engine.levelling == "track" and Settings().get("volume_levelling") == "track"
    seg.changed.emit("album")
    assert win.engine.levelling == "album"
    seg.changed.emit("off")
    assert win.engine.levelling == "off"


def test_the_playing_songs_gain_is_in_the_now_playing_tooltip(qtbot, lib):
    win = build(qtbot)
    win.engine.level_resolver = lv.LevelResolver(reader=lambda p: lv.LevelInfo(track_db=-5.5, track_peak=0.9),
                                                 deck_db=None)
    win.set_setting("volume_levelling", "track")
    win.songs_pane.view.selectRow(0) if hasattr(win.songs_pane, "view") else None
    win.engine.set_queue([main_window.queue_item(win.cache.tracks[0])], 0)
    win.tick()
    tip = win.transport.left.toolTip()
    assert "-5.5 dB" in tip and "track gain" in tip
    win.set_setting("volume_levelling", "off")
    win.tick()
    assert win.transport.left.toolTip() == ""
    win.set_setting("volume_levelling", "track")
    win.tick()
    win.set_language("ja")                                     # a rebuilt window keeps showing the gain
    win.tick()
    assert "音量の均一化: -5.5 dB（トラックゲイン）" in win.transport.left.toolTip()


def test_levelling_text_covers_every_source_and_the_limiter():
    for src, text in (("album", "album gain"), ("soundcheck", "iTunes Sound Check"), ("deck", "moum deck auto gain")):
        assert text in main_window.MainWindow.level_text(lv.Applied(0.5, -6.0, -6.0, src))
    assert "does not clip" in main_window.MainWindow.level_text(lv.Applied(1.2, 1.6, 6.0, "track", limited=True))
    assert "soft limiter" in main_window.MainWindow.level_text(lv.Applied(2.0, 6.0, 6.0, "track", soft_limit=True))
    assert "no gain data" in main_window.MainWindow.level_text(lv.NO_GAIN)


def test_playback_rows_are_japanese(qtbot, lib, windows):
    win = build(qtbot)
    win.set_language("ja")
    p = open_playback(win)
    assert p.row("音量の均一化") is not None and p.row("排他モード") is not None and p.row("クロスフェード") is not None
    assert "ギャップレスのまま" in p.row("クロスフェード").hint.text()
    assert i18n.missing() == set()
