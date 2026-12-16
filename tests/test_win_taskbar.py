"""Windows taskbar identity: version, AppUserModelID order in main, relaunch command, never-raise."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

import moum_player
from moum_player import win_taskbar


def test_version_and_app_id():
    assert moum_player.__version__ == "1.3.24"
    assert moum_player.APP_USER_MODEL_ID


def test_app_id_set_before_qapplication(monkeypatch):
    from PySide6 import QtWidgets

    from moum_player import main as main_mod
    from moum_player.platform import appid

    events: list[str] = []
    monkeypatch.setattr(appid, "set_app_user_model_id", lambda i: events.append(f"id:{i}") or True)

    from moum_player.ui import theme

    monkeypatch.setattr(theme, "platform_default", lambda: None)
    monkeypatch.setattr(theme, "no_ghosting", lambda: None)

    class Stop(Exception):
        pass

    class FakeApp(QtWidgets.QApplication):        # keeps pytest-qt's isinstance / instance() checks working
        def __new__(cls, *a, **k):                # (before the C++ "one QApplication" check)
            events.append("qapp")
            raise Stop

    monkeypatch.setattr(QtWidgets, "QApplication", FakeApp)
    with pytest.raises(Stop):
        main_mod.main([])
    assert events == [f"id:{moum_player.APP_USER_MODEL_ID}", "qapp"]


def test_relaunch_command_prefers_pythonw(tmp_path):
    (tmp_path / "python.exe").write_bytes(b"")
    (tmp_path / "pythonw.exe").write_bytes(b"")
    cmd = win_taskbar.relaunch_command(["python.exe", "-m", "moum_player.main"], str(tmp_path / "python.exe"))
    assert Path(cmd.split(" -m")[0].strip('"')).name == "pythonw.exe"
    assert cmd.endswith("-m moum_player.main")


def test_relaunch_command_keeps_python_without_pythonw(tmp_path):
    (tmp_path / "python.exe").write_bytes(b"")
    cmd = win_taskbar.relaunch_command(["python", "-m", "moum_player.main", "a b"], str(tmp_path / "python.exe"))
    assert "python.exe" in cmd and "pythonw" not in cmd
    assert '-m moum_player.main "a b"' in cmd


def test_relaunch_command_quotes_spaces(tmp_path):
    d = tmp_path / "with space"
    d.mkdir()
    (d / "pythonw.exe").write_bytes(b"")
    cmd = win_taskbar.relaunch_command(["pythonw.exe", "-m", "moum_player.main"], str(d / "pythonw.exe"))
    assert cmd.startswith('"') and "with space" in cmd


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_apply_never_raises(monkeypatch):
    from PySide6.QtGui import QGuiApplication

    monkeypatch.setattr(QGuiApplication, "platformName", staticmethod(lambda: "windows"))

    class Boom:
        def winId(self):
            raise RuntimeError("no hwnd")

    assert win_taskbar.apply_to_window(Boom()) is False
    monkeypatch.setattr(win_taskbar, "_write_props", lambda *a: (_ for _ in ()).throw(OSError("x")))
    assert win_taskbar.apply_to_window(Boom()) is False
    assert win_taskbar.read_back(Boom()) == {}


def test_noop_off_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert win_taskbar.apply_to_window(object()) is False
    assert win_taskbar.read_back(object()) == {}

