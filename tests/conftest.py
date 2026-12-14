import os
import sqlite3
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"
for p in (SRC, Path(__file__).resolve().parent):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_REAL_CONNECT = sqlite3.connect


def _looks_real(target) -> bool:
    r"""True for a path inside the real %APPDATA%\moum_deck or moum_player folders."""
    appdata = os.environ.get("MOUM_REAL_APPDATA_FOR_GUARD") or os.environ.get("APPDATA", "")
    if not appdata:
        return False
    t = str(target).replace("\\", "/").lower()
    a = appdata.replace("\\", "/").lower()
    return a in t and ("moum_deck" in t or "moum_player" in t)


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    r"""Every test: player data dir AND deck data dir point into tmp_path; any attempt to
    open a database under the real %APPDATA%\moum_deck fails the test; no real audio device."""
    player_dir = tmp_path / "player_appdata"
    deck_dir = tmp_path / "deck_appdata"
    player_dir.mkdir()
    deck_dir.mkdir()
    monkeypatch.setenv("MOUM_PLAYER_APP_DATA_DIR", str(player_dir))
    monkeypatch.setenv("MOUM_DECK_APP_DATA_DIR", str(deck_dir))
    # "Copy and organise" (P2 import) never writes into the real ~/Music
    monkeypatch.setenv("MOUM_PLAYER_MUSIC_DIR", str(tmp_path / "music_library"))

    def guarded_connect(database, *a, **kw):
        if _looks_real(database):
            raise AssertionError(f"test tried to open a real data file: {database}")
        return _REAL_CONNECT(database, *a, **kw)

    monkeypatch.setattr(sqlite3, "connect", guarded_connect)

    from moum_player.audio import output

    def no_hardware(self, *a, **kw):
        raise AssertionError("test tried to open a real audio device")

    monkeypatch.setattr(output.SoundDeviceOutput, "open", no_hardware)


@pytest.fixture(autouse=True)
def _english_ui():
    from moum_player.ui import i18n

    i18n.set_language("en")
    i18n.clear_missing()
    yield
    i18n.set_language("en")
    i18n.apply_qt_translator()                  # takes Qt's Japanese translator off again


@pytest.fixture(autouse=True)
def _ui_defaults():
    """Each test starts from the light theme at 100 % with a fresh artwork cache (whose disk
    cache lives in that test's own player data folder)."""
    yield
    from moum_player.ui import artwork_cache, theme

    artwork_cache.reset()
    theme.set_zoom(100)
    theme.apply("light")


def register_cjk_fonts() -> None:
    """The offscreen platform does not see Windows' fonts: register the CJK fallbacks, so
    Japanese text is measured and drawn with real glyphs (not boxes) in tests."""
    from PySide6.QtGui import QFontDatabase

    for f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc", "meiryo.ttc"):
        p = Path("C:/Windows/Fonts") / f
        if p.exists():
            QFontDatabase.addApplicationFont(str(p))


@pytest.fixture
def qapp_cjk(qapp):
    register_cjk_fonts()
    return qapp


@pytest.fixture
def deck_db_path(tmp_path):
    from moum_player import paths
    return paths.default_deck_db_path()


class FakeAutostartBackend:
    """An in-memory stand-in for the Run key / LaunchAgent: no test ever touches the real registry."""

    def __init__(self):
        self.value = None
        self.off = False

    def read(self):
        return self.value

    def write(self, args):
        import subprocess

        self.value = subprocess.list2cmdline(args)
        self.off = False

    def remove(self):
        self.value = None

    def switched_off(self):
        return self.off


@pytest.fixture(autouse=True)
def _no_real_autostart(monkeypatch):
    from moum_player.platform import autostart

    fake = FakeAutostartBackend()
    monkeypatch.setattr(autostart, "default_backend", lambda: fake)
    return fake
