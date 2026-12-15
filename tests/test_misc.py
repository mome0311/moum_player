import ast
import json
import sys
from pathlib import Path

import pytest

from moum_player import paths
from moum_player.audio import devices
from moum_player.platform import mediakeys
from moum_player.settings import DEFAULTS, Settings
from moum_player.ui import i18n, theme

SRC = Path(__file__).resolve().parent.parent / "src" / "moum_player"


# ---- settings ----------------------------------------------------------------------------------
def test_settings_roundtrip_in_player_dir(tmp_path):
    s = Settings()
    assert s.path.parent == paths.app_data_dir() and tmp_path in s.path.parents
    s.set("theme", "dark")
    s.set("volume", 0.3)
    s.set("output_device", {"name": "X", "hostapi": "MME"})
    assert s.save()
    s2 = Settings()
    assert s2.get("theme") == "dark" and s2.get("volume") == 0.3 and s2.get("output_device")["name"] == "X"


def test_settings_defaults_when_missing_or_corrupt(tmp_path):
    assert Settings().data == DEFAULTS
    (paths.app_data_dir() / "settings.json").write_text("{not json", encoding="utf-8")
    assert Settings().data == DEFAULTS
    (paths.app_data_dir() / "settings.json").write_text("[1,2]", encoding="utf-8")
    assert Settings().data == DEFAULTS


def test_settings_validates_types_and_ignores_unknown(tmp_path):
    (paths.app_data_dir() / "settings.json").write_text(json.dumps(
        {"volume": 7, "repeat": "banana", "theme": 5, "output_device": "x", "mystery": 1, "shuffle": "yes"}),
        encoding="utf-8")
    s = Settings()
    assert s.get("volume") == 1.0 and s.get("repeat") == "off" and s.get("theme") == "dark"
    assert s.get("output_device") is None and s.get("shuffle") is False and "mystery" not in s.data


def test_dark_is_the_default_and_older_light_files_move_once(tmp_path):
    f = paths.app_data_dir() / "settings.json"
    assert Settings().get("theme") == "dark"                                  # no file yet
    f.write_text(json.dumps({"theme": "light", "volume": 0.5}), encoding="utf-8")   # an older version's file
    s = Settings()
    assert s.get("theme") == "dark" and s.get("dark_default_done") is True and s.get("volume") == 0.5
    s.set("theme", "light")                                                   # picked light afterwards: kept
    s.save()
    assert Settings().get("theme") == "light"


def test_a_new_install_starts_dark(tmp_path):
    from moum_player.ui import theme

    try:
        assert theme.apply(Settings().get("theme")) == "dark" and theme.is_dark()      # no settings file yet
        assert theme.normalize(None) == "dark" and theme.normalize("sepia") == "dark"  # anything unknown: dark too
    finally:
        theme.apply("light")                                                         # the tests' own default


def test_settings_set_unknown_key_rejected():
    with pytest.raises(KeyError):
        Settings().set("nope", 1)


def test_player_never_writes_deck_dir(tmp_path):
    Settings().save()
    assert not paths.deck_app_data_dir().joinpath("settings.json").exists()


# ---- i18n ------------------------------------------------------------------------------------
def test_tr_english_default_and_placeholders():
    assert i18n.tr("Loaded {n} tracks", n=3) == "Loaded 3 tracks"
    assert i18n.trn("{n} track", "{n} tracks", 1) == "1 track"


def test_japanese_translates_descriptions_and_labels():
    i18n.set_language("ja")
    assert i18n.tr("Nothing is playing") == "再生中の曲はありません"
    assert i18n.tr("Loaded {n} tracks", n=5) == "5曲を読み込みました"
    assert i18n.tr("Add to queue") == "キューに追加"          # labels are Japanese too (decision Y)
    assert i18n.tr("Songs") == "曲"
    assert i18n.tr("moum player") == "moum player"           # proper nouns stay
    assert i18n.missing() == set()
    i18n.tr("A label nobody translated")
    assert "A label nobody translated" in i18n.missing()
    assert i18n.tr(i18n.tr("Songs")) == "曲"                 # a tr() text handed on is not translated twice


def test_every_translated_string_in_source_has_a_japanese_entry():
    from moum_player.ui.i18n_ja import JA
    missing = []
    for f in SRC.rglob("*.py"):
        if f.name.startswith("i18n"):
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("tr", "trn") and node.args \
                    and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                text = node.args[0].value
                if text not in JA and i18n._needs_entry(text):
                    missing.append((f.name, text))
    assert missing == []


def test_japanese_placeholders_match_english():
    import re
    from moum_player.ui.i18n_ja import JA
    for en, ja in JA.items():
        assert sorted(re.findall(r"\{[^}]*\}", en)) == sorted(re.findall(r"\{[^}]*\}", ja)), en


# ---- theme -------------------------------------------------------------------------------------
# the mock-up README's "Design Tokens" (final values); the surfaces are moum deck v4's
README_TOKENS = {
    "light": {"GROUND": "#d4ccc3", "TILE": "#c9c0b6", "RAISED": "#e3ddd5", "PAPER": "#f8f6f2", "WELL": "#b9afa4",
              "GROOVE": "#a3998e", "INK": "#141312", "MUTE": "#5d564e", "SOFT": "#857c72", "ACC": "#0b7f78",
              "ACC_INK": "#ffffff", "ACC_SOFT": "#cfe3df", "WARN": "#e8453c", "LOCKED": "#e0a400"},
    "dark": {"GROUND": "#161514", "TILE": "#22201e", "RAISED": "#2f2c29", "PAPER": "#1b1a18", "WELL": "#3b3733",
             "GROOVE": "#57514b", "INK": "#f1ede8", "MUTE": "#ada59c", "SOFT": "#7f786f", "ACC": "#3cc4b8",
             "ACC_INK": "#0b1413", "ACC_SOFT": "#1d3734", "WARN": "#ff6b5e", "LOCKED": "#e0a400"},
}
DECK_IDENTITY = {"#ff6a1a", "#2f6bff", "#3d78ff"}      # S2 orange, DDJ blue (light / dark)


@pytest.mark.parametrize("name", ["light", "dark"])
def test_theme_tokens_match_readme_and_accent_differs_from_deck(name):
    pal = theme.PALETTES[name]
    assert pal == README_TOKENS[name]
    assert pal["ACC"].lower() not in DECK_IDENTITY


def test_theme_apply_switches_module_tokens():
    theme.apply("dark")
    assert theme.current_name() == "dark" and theme.INK == "#f1ede8" and theme.ACCENT == theme.ACC == "#3cc4b8"
    assert "#57514b" in theme.STYLESHEET                     # scroll bar thumb = --groove
    theme.apply("light")
    assert theme.current_name() == "light" and theme.GROUND == "#d4ccc3"
    theme.apply("nonsense")
    assert theme.current_name() == "dark"                    # unknown: the default (dark)
    theme.apply("light")


def test_bundled_font_files_and_license_present():
    names = {p.name for p in theme.FONT_DIR.iterdir()}
    assert {"InterTight-Regular.ttf", "InterTight-Bold.ttf", "OFL.txt"} <= names


def test_fonts_load(qapp):
    assert theme.load_fonts().startswith("Inter Tight")


# ---- devices -----------------------------------------------------------------------------------
class FakeSD:
    def __init__(self):
        self.default = type("D", (), {"device": (0, 2)})()

    def query_hostapis(self):
        return [{"name": "MME"}, {"name": "Windows WASAPI"}]

    def query_devices(self, device=None):
        devs = [
            {"name": "Speakers", "hostapi": 0, "max_output_channels": 2, "default_samplerate": 44100.0},
            {"name": "Mic", "hostapi": 0, "max_output_channels": 0, "default_samplerate": 44100.0},
            {"name": "Speakers", "hostapi": 1, "max_output_channels": 2, "default_samplerate": 48000.0},
        ]
        return devs if device is None else devs[device]


@pytest.fixture
def fake_sd(monkeypatch):
    fake = FakeSD()
    monkeypatch.setattr(devices, "_sd", lambda: fake)
    return fake


def test_list_output_devices_filters_inputs_and_keeps_hostapi(fake_sd):
    out = devices.list_output_devices()
    assert [(d.index, d.name, d.hostapi) for d in out] == [(0, "Speakers", "MME"), (2, "Speakers", "Windows WASAPI")]
    assert out[1].key == ("Speakers", "Windows WASAPI") and out[1].samplerate == 48000.0


def test_resolve_device_uses_name_and_hostapi_pair(fake_sd):
    assert devices.resolve_device("Speakers", "Windows WASAPI") == 2
    assert devices.resolve_device("Speakers", "MME") == 0
    assert devices.resolve_device("Speakers", "Gone API") == "Speakers"       # falls back to the bare name
    assert devices.resolve_device("Speakers") == "Speakers"


def test_default_samplerate(fake_sd):
    assert devices.default_samplerate(None) == 48000.0
    assert devices.default_samplerate(0) == 44100.0


# ---- media keys ----------------------------------------------------------------------------------
class FakeApi:
    def __init__(self, refuse=()):
        self.refuse, self.registered, self.unregistered = set(refuse), {}, []

    def register(self, hid, vk):
        if vk in self.refuse:
            return False
        self.registered[hid] = vk
        return True

    def unregister(self, hid):
        self.unregistered.append(hid)


@pytest.fixture
def force_win(monkeypatch):
    monkeypatch.setattr(mediakeys.sys, "platform", "win32")


def test_mediakeys_register_and_dispatch(force_win):
    got, api = [], FakeApi()
    mk = mediakeys.MediaKeys(got.append, api=api, backend="hotkey")
    assert mk.start() == "hotkey"
    assert set(api.registered.values()) == {0xB0, 0xB1, 0xB2, 0xB3}
    assert mk.dispatch(mediakeys.WM_HOTKEY, 0x6D01) == "toggle"
    assert mk.dispatch(mediakeys.WM_HOTKEY, 0x6D02) == "next"
    assert mk.dispatch(mediakeys.WM_HOTKEY, 0x6D03) == "previous"
    assert mk.dispatch(mediakeys.WM_HOTKEY, 0x6D04) == "stop"
    assert mk.dispatch(0x0100, 0x6D01) is None and mk.dispatch(mediakeys.WM_HOTKEY, 1) is None
    assert got == ["toggle", "next", "previous", "stop"]
    mk.stop()
    assert sorted(api.unregistered) == sorted(mediakeys.HOTKEYS) and mk.status == "stopped"
    assert mk.dispatch(mediakeys.WM_HOTKEY, 0x6D01) is None


def test_mediakeys_partial_and_failed(force_win):
    mk = mediakeys.MediaKeys(lambda a: None, api=FakeApi(refuse={0xB3}), backend="hotkey")
    assert mk.start() == "partial"
    mk2 = mediakeys.MediaKeys(lambda a: None, api=FakeApi(refuse={0xB0, 0xB1, 0xB2, 0xB3}), backend="hotkey")
    assert mk2.start() == "failed"


def test_mediakeys_auto_falls_back_when_smtc_missing(force_win):
    mk = mediakeys.MediaKeys(lambda a: None, api=FakeApi(), backend="auto")
    assert mk.start() in ("hotkey", "smtc")        # winrt is not a requirement; without it: hotkey


def test_mediakeys_unsupported_off_windows(monkeypatch):
    monkeypatch.setattr(mediakeys.sys, "platform", "linux")
    assert mediakeys.MediaKeys(lambda a: None).start() == "unsupported"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows MSG structure")
def test_native_message_decoding(force_win):
    import ctypes
    from ctypes import wintypes

    class MSG(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT), ("wParam", wintypes.WPARAM),
                    ("lParam", wintypes.LPARAM), ("time", wintypes.DWORD), ("pt", wintypes.POINT)]

    got = []
    mk = mediakeys.MediaKeys(got.append, api=FakeApi(), backend="hotkey")
    mk.start()
    msg = MSG(None, mediakeys.WM_HOTKEY, 0x6D01, 0, 0, wintypes.POINT(0, 0))
    assert mk.handle_native_message(b"windows_generic_MSG", ctypes.addressof(msg)) == "toggle"
    assert mk.handle_native_message(b"xcb_generic_event_t", ctypes.addressof(msg)) is None
    assert got == ["toggle"]
    mk.stop()
