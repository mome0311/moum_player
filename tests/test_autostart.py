"""Open at sign-in: the command, the (fake) registry / LaunchAgent backends, the Settings rows. No test touches the
real registry: conftest swaps the backend for an in-memory one."""
import plistlib
import subprocess
import sys

from conftest import FakeAutostartBackend
from moum_player.platform import autostart
from moum_player.platform.autostart import Autostart, MacBackend
from test_ui_u3 import build, lib  # noqa: F401


def test_launch_args_use_pythonw_and_a_one_line_launcher(tmp_path):
    (tmp_path / "python.exe").write_bytes(b"")
    (tmp_path / "pythonw.exe").write_bytes(b"")
    a = autostart.launch_args(False, executable=str(tmp_path / "python.exe"), src_dir=str(tmp_path / "src"))
    if sys.platform == "win32":
        assert a[0].endswith("pythonw.exe")
    assert a[1] == "-c" and "moum_player.main" in a[2] and "--minimized" not in a
    assert autostart.launch_args(True, executable=str(tmp_path / "python.exe"))[-1] == "--minimized"
    cmd = subprocess.list2cmdline(a)
    assert cmd.count('"') >= 2 and "sys.path.insert" in cmd


def test_enable_disable_and_state_come_from_the_backend():
    be = FakeAutostartBackend()
    au = Autostart(be)
    assert au.supported() and not au.is_enabled()
    assert au.enable(False) and au.is_enabled() and not au.is_minimized()
    assert au.enable(True) and au.is_minimized()
    be.off = True                                   # Task Manager switched it off: the checkbox says off
    assert not au.is_enabled()
    assert au.disable() and be.read() is None and not au.is_enabled()


def test_a_failing_backend_never_raises():
    class Bad(FakeAutostartBackend):
        def write(self, args):
            raise PermissionError("locked")

        def read(self):
            raise OSError("no")

    au = Autostart(Bad())
    assert au.enable() is False and au.is_enabled() is False and au.is_minimized() is False


def _unsupported() -> Autostart:
    au = Autostart.__new__(Autostart)
    au.backend, au._args = None, autostart.launch_args
    return au


def test_unsupported_system_has_no_backend():
    au = _unsupported()
    assert not au.supported() and not au.is_enabled() and au.enable() is False and au.disable() is True


def test_mac_launch_agent_plist(tmp_path):
    be = MacBackend(tmp_path / "LaunchAgents")
    au = Autostart(be, args_factory=lambda minimized=False: ["/usr/bin/python3", "-c", "x"]
                   + (["--minimized"] if minimized else []))
    assert not au.is_enabled()
    assert au.enable(True)
    data = plistlib.loads(be.path.read_bytes())
    assert data["RunAtLoad"] is True and data["ProgramArguments"][-1] == "--minimized"
    assert data["Label"] == autostart.MAC_LABEL
    assert au.is_enabled() and au.is_minimized()
    au.disable()
    assert not be.path.exists() and not au.is_enabled()


def test_started_minimized_flag():
    assert autostart.started_minimized(["--minimized"]) and not autostart.started_minimized([])


def test_settings_row_shows_the_real_state_and_writes_through(qtbot, lib, _no_real_autostart):
    be = _no_real_autostart
    win = build(qtbot)
    win.open_settings("general")
    p = win.settings_panel()
    t = p.controls["Open at sign-in"]
    assert not t.isChecked() and not p.controls["Start minimized at sign-in"].isEnabled()
    t.setChecked(True)
    assert be.value is not None and "--minimized" not in be.value
    p = win.settings_panel()
    assert p.controls["Open at sign-in"].isChecked() and p.controls["Start minimized at sign-in"].isEnabled()
    p.controls["Start minimized at sign-in"].setChecked(True)
    assert "--minimized" in be.value and win.settings.get("start_minimized_at_signin") is True
    win.settings_panel().controls["Open at sign-in"].setChecked(False)
    assert be.value is None
    win.close_settings_window()


def test_checkbox_follows_the_system_not_settings_json(qtbot, lib, _no_real_autostart):
    _no_real_autostart.write(["x"])                  # the entry exists although settings.json never heard of it
    win = build(qtbot)
    win.open_settings("general")
    assert win.settings_panel().controls["Open at sign-in"].isChecked()
    win.close_settings_window()


def test_unsupported_system_row_is_disabled_with_a_reason(qtbot, lib):
    win = build(qtbot)
    win.autostart = _unsupported()
    win.open_settings("general")
    t = win.settings_panel().controls["Open at sign-in"]
    assert not t.isEnabled() and t.toolTip()
    win.close_settings_window()


def test_write_failure_says_so_in_a_toast(qtbot, lib, _no_real_autostart):
    win = build(qtbot)
    win.autostart = Autostart(_no_real_autostart)

    def boom(args):
        raise PermissionError("x")

    _no_real_autostart.write = boom
    win.set_autostart(True)
    assert "sign-in" in win.toast_text()
