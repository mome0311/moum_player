"""Settings > Export made real: the defaults preselect the export panel, verified copies (size + checksum, one
retry, cancel), eject only for removable drives (always a fake here), the settings' validation, Japanese text.
tmp data only; nothing is ever ejected."""
import json
import sys

import pytest
from PySide6.QtWidgets import QApplication

from moum_player.library import export_deck_usb as usb
from moum_player.settings import Settings
from moum_player.ui import i18n
from moum_player.ui.export_panel import PRESETS, ExportContext, ExportPanel, pick_dest
from test_export_formats import _export, lib  # noqa: F401  (the fixture)
from test_playback_settings import panel
from test_ui_u3 import build

DRIVES = [
    {"id": "E:\\", "name": "STICK", "kind": "Drive", "fs": "exFAT", "cap": 64, "free": 60, "last": "", "bus": "removable",
     "eject": True},
    {"id": "F:\\", "name": "EXT", "kind": "Drive", "fs": "NTFS", "cap": 2000, "free": 900, "last": "", "bus": "usb",
     "eject": True},
    {"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": ""},
]


@pytest.fixture(autouse=True)
def cached_read_back(monkeypatch):
    """Most tests replace _hash_file to fake a bad copy: the read past the OS cache is off unless a test turns it on."""
    monkeypatch.setattr(usb, "_hash_uncached", lambda path, cancel: None)


# ---- settings ----------------------------------------------------------------------------------------------------------
def test_defaults_and_validation(tmp_path):
    s = Settings(tmp_path / "s.json")
    assert (s.get("export_default_dest"), s.get("export_default_purpose")) == ("usb", "dj")
    assert s.get("export_verify") is True and s.get("export_eject") is True
    (tmp_path / "s.json").write_text(json.dumps({"export_default_dest": "cloud", "export_default_purpose": 3,
                                                 "export_verify": "yes", "export_eject": 0}), encoding="utf-8")
    s = Settings(tmp_path / "s.json")
    assert (s.get("export_default_dest"), s.get("export_default_purpose")) == ("usb", "dj")
    assert s.get("export_verify") is True and s.get("export_eject") is True        # wrong types fall back
    (tmp_path / "s.json").write_text(json.dumps({"export_default_dest": "hdd", "export_default_purpose": "backup",
                                                 "export_verify": False, "export_eject": False}), encoding="utf-8")
    s = Settings(tmp_path / "s.json")
    assert (s.get("export_default_dest"), s.get("export_default_purpose")) == ("hdd", "backup")
    assert s.get("export_verify") is False and s.get("export_eject") is False


# ---- preselection ------------------------------------------------------------------------------------------------------
def test_pick_dest():
    assert pick_dest(DRIVES, "usb") == "E:\\" and pick_dest(DRIVES, "hdd") == "F:\\" and pick_dest(DRIVES, "folder") == "folder"
    only_folder = DRIVES[2:]
    assert pick_dest(only_folder, "usb") == "folder" and pick_dest(only_folder, "hdd") == "folder"
    system = [{"id": "C:\\", "name": "C", "kind": "System drive", "cap": 500, "free": 100, "bus": "fixed"}, *only_folder]
    assert pick_dest(system, "usb") == "folder"                         # never the system drive
    internal = [{"id": "D:\\", "name": "D", "kind": "Drive", "cap": 500, "free": 100, "bus": "fixed"}, *only_folder]
    assert pick_dest(internal, "hdd") == "D:\\"


@pytest.mark.parametrize("dest,purpose,verify,eject", [("usb", "dj", True, True), ("hdd", "backup", False, False),
                                                        ("folder", "pc", True, False)])
def test_panel_opens_with_the_defaults(qtbot, lib, dest, purpose, verify, eject):  # noqa: F811
    ctx = ExportContext(tracks=list(lib["data"].tracks), deck_db=lib["db"], roots=[str(lib["music"])],
                        defaults={"dest": dest, "purpose": purpose, "verify": verify, "eject": eject})
    p = ExportPanel(DRIVES, len(ctx.tracks), 3.0, [], ctx=ctx)
    qtbot.addWidget(p)
    want = {"usb": "E:\\", "hdd": "F:\\", "folder": "folder"}[dest]
    assert p.state["dest"] == want and p.dest_cards[want].isChecked()
    assert p.state["preset"] == purpose
    assert p.state["mode"] == PRESETS[purpose][3] and p.state["layout"] == PRESETS[purpose][4]
    assert p.state["incl"] == PRESETS[purpose][2]
    assert p.state["verify"] is verify and p.state["eject"] is eject
    # the choices made in the panel are for this export only
    other = "backup" if purpose != "backup" else "dj"
    p.set_value("preset", other)
    assert p.state["preset"] == other
    p2 = ExportPanel(DRIVES, len(ctx.tracks), 3.0, [], ctx=ctx)               # the next panel opens with the setting again
    qtbot.addWidget(p2)
    assert p2.state["preset"] == purpose


def test_main_window_passes_the_settings_to_the_panel(qtbot, lib, tmp_path, monkeypatch):  # noqa: F811
    s = Settings()
    s.set("export_default_purpose", "backup")
    s.set("export_verify", False)
    from moum_player.ui import export_panel
    monkeypatch.setattr(export_panel, "mounted_drives", lambda: DRIVES)        # never this machine's real drives
    win = build(qtbot, s)
    win.actions_by_name["export"].trigger()
    p = win.overlay.panel
    assert p.state["preset"] == "backup" and p.state["verify"] is False
    win.close_overlay()
    s.set("export_default_dest", "folder")
    win.actions_by_name["export"].trigger()
    assert win.overlay.panel.state["dest"] == "folder"


def test_settings_rows_are_live(qtbot, lib):  # noqa: F811
    win = build(qtbot)
    win.open_settings("export")
    QApplication.processEvents()
    p = panel(win)
    for name in ("Default destination", "Default purpose", "Verify files after copying", "Eject when finished"):
        assert p.controls[name].isEnabled(), name
    p.controls["Verify files after copying"].setChecked(False)
    p.controls["Eject when finished"].setChecked(False)
    p.controls["Default purpose"].changed.emit("backup")
    p.controls["Default destination"].changed.emit("hdd")
    s = Settings()
    assert s.get("export_verify") is False and s.get("export_eject") is False
    assert s.get("export_default_purpose") == "backup" and s.get("export_default_dest") == "hdd"


# ---- verified copies ---------------------------------------------------------------------------------------------------
def _run(lib, tmp_path, verify=True, cancel=None):  # noqa: F811
    ts, ex, pls = _export(lib)
    drive = tmp_path / "USB"
    seen = []
    res = usb.run(usb.plan(ts, drive, "deck", "add"), pls, ex, usb.Options(verify=verify),
                  progress=lambda *a: seen.append(a[0]), cancel=cancel)
    return res, drive, seen


def test_verified_copy_ok(lib, tmp_path):  # noqa: F811
    res, drive, seen = _run(lib, tmp_path)
    assert res.copied == 3 and res.verified == 3 and not res.failed and not res.mismatched and res.retried == 0
    assert "verify" in seen
    assert not list(drive.rglob("*.moum-part"))
    for f in lib["files"]:
        assert f.is_file()                                              # sources untouched


def test_verify_off_reads_nothing_back(lib, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(usb, "_hash_file", lambda *a: pytest.fail("the copy must not be read back"))
    res, _drive, seen = _run(lib, tmp_path, verify=False)
    assert res.copied == 3 and res.verified == 0 and "verify" not in seen


def test_mismatch_is_retried_once_then_ok(lib, tmp_path, monkeypatch):  # noqa: F811
    real, calls = usb._hash_file, {"n": 0}

    def flaky(path, cancel):
        calls["n"] += 1
        size, h = real(path, cancel)
        return (size, "0" * 32) if calls["n"] == 1 else (size, h)       # only the very first read-back is wrong
    monkeypatch.setattr(usb, "_hash_file", flaky)
    res, drive, _ = _run(lib, tmp_path)
    assert res.copied == 3 and res.verified == 3 and res.retried == 1 and not res.failed
    assert any("VERIFY RETRY" in line for line in res.log)


def test_mismatch_twice_is_reported_and_not_kept(lib, tmp_path, monkeypatch):  # noqa: F811
    real = usb._hash_file

    def bad_for_two(path, cancel):
        size, h = real(path, cancel)
        return (size, "f" * 32) if "02 Two" in str(path) else (size, h)
    monkeypatch.setattr(usb, "_hash_file", bad_for_two)
    res, drive, _ = _run(lib, tmp_path)
    two = lib["files"][1]
    assert res.copied == 2 and res.verified == 2 and res.mismatched == [str(two)] and res.retried == 1
    assert (str(two), "verify failed") in res.failed and any("VERIFY FAILED" in line for line in res.log)
    assert not list(drive.rglob("02 Two*"))                             # the bad copy is not left on the drive
    assert two.is_file()                                                # the source is never deleted
    assert not list(drive.rglob("*.moum-part"))


def test_size_mismatch_is_caught(lib, tmp_path, monkeypatch):  # noqa: F811
    real = usb._hash_file
    def off_by_one(p, c):
        size, h = real(p, c)
        return size + 1, h
    monkeypatch.setattr(usb, "_hash_file", off_by_one)
    res, drive, _ = _run(lib, tmp_path)
    assert res.copied == 0 and len(res.mismatched) == 3 and res.retried == 3
    assert not list(drive.rglob("*.moum-part")) and all(f.is_file() for f in lib["files"])


def test_cancel_during_verify_leaves_no_partial_file(lib, tmp_path, monkeypatch):  # noqa: F811
    state = {"verifying": False}
    real = usb._hash_file

    def hashing(path, cancel):
        state["verifying"] = True
        return real(path, cancel)
    monkeypatch.setattr(usb, "_hash_file", hashing)
    res, drive, _ = _run(lib, tmp_path, cancel=lambda: state["verifying"])
    assert res.cancelled and res.copied == 0 and not res.failed
    assert not list(drive.rglob("*.moum-part")) and not list(drive.rglob("*.flac"))
    assert all(f.is_file() for f in lib["files"])


# ---- eject -------------------------------------------------------------------------------------------------------------
def _eject_panel(qtbot, lib, tmp_path, drive, eject, toasts, setting=True):  # noqa: F811
    ctx = ExportContext(tracks=list(lib["data"].tracks), playlists=list(lib["data"].playlists), deck_db=lib["db"],
                        roots=[str(lib["music"])], eject=eject, toast=toasts.append,
                        defaults={"dest": "folder", "eject": setting, "verify": True})
    drives = [dict(drive, id=str(tmp_path / "vol")), DRIVES[2]]
    p = ExportPanel(drives, len(ctx.tracks), 3.0, [], ctx=ctx)
    qtbot.addWidget(p)
    p.state["dest"] = drives[0]["id"]
    p.rebuild()
    return p


def _go(qtbot, p, monkeypatch):
    from moum_player.library import deck_sync

    monkeypatch.setattr(deck_sync, "deck_running", lambda *a, **k: False)
    assert p.wait_plan() and p.can_export()[0]
    p.start()
    assert p.wait()
    qtbot.waitUntil(lambda: p.state["step"] == "done", timeout=10000)


def test_eject_is_called_for_a_removable_drive(qtbot, lib, tmp_path, monkeypatch):  # noqa: F811
    calls, toasts = [], []
    p = _eject_panel(qtbot, lib, tmp_path, DRIVES[0], lambda root: calls.append(root) or True, toasts)
    _go(qtbot, p, monkeypatch)
    assert calls == [str(tmp_path / "vol")] and p.state["ejected"] and not toasts


def test_eject_failure_gives_a_toast_and_keeps_the_result(qtbot, lib, tmp_path, monkeypatch):  # noqa: F811
    toasts = []
    p = _eject_panel(qtbot, lib, tmp_path, DRIVES[0], lambda root: False, toasts)
    _go(qtbot, p, monkeypatch)
    res = p.state["result"]
    assert res.copied == 3 and res.eject_failed and not res.ejected
    assert toasts == ["The drive could not be ejected. Use Safely Remove Hardware before unplugging it."]
    i18n.set_language("ja")
    try:
        assert i18n.tr("The drive could not be ejected. Another app may be using it.") == \
            "ドライブを取り出せませんでした。ほかのアプリが使用中の可能性があります。"
    finally:
        i18n.set_language("en")


def test_an_eject_that_raises_does_not_lose_the_export(qtbot, lib, tmp_path, monkeypatch):  # noqa: F811
    def boom(root):
        raise OSError("busy")
    toasts = []
    p = _eject_panel(qtbot, lib, tmp_path, DRIVES[0], boom, toasts)
    _go(qtbot, p, monkeypatch)
    res = p.state["result"]
    assert res.copied == 3 and res.eject_failed and not res.ejected
    assert toasts == ["The drive could not be ejected. Use Safely Remove Hardware before unplugging it."]


def test_no_eject_for_a_fixed_drive_a_folder_or_the_setting_off(qtbot, lib, tmp_path, monkeypatch):  # noqa: F811
    calls, toasts = [], []
    fixed = dict(DRIVES[0], bus="fixed", eject=False)
    p = _eject_panel(qtbot, lib, tmp_path, fixed, lambda r: calls.append(r) or True, toasts)
    _go(qtbot, p, monkeypatch)
    assert not calls and not p.state["ejected"]
    # a folder
    ctx = ExportContext(tracks=list(lib["data"].tracks), deck_db=lib["db"], roots=[str(lib["music"])],
                        eject=lambda r: calls.append(r) or True, toast=toasts.append, defaults={"eject": True})
    p2 = ExportPanel([DRIVES[2]], len(ctx.tracks), 3.0, [], ctx=ctx)
    qtbot.addWidget(p2)
    p2.state.update(dest="folder", folder=str(tmp_path / "plain"))
    p2.rebuild()
    _go(qtbot, p2, monkeypatch)
    assert not calls
    # the setting off, on a removable drive
    p3 = _eject_panel(qtbot, lib, tmp_path / "x", DRIVES[0], lambda r: calls.append(r) or True, toasts, setting=False)
    _go(qtbot, p3, monkeypatch)
    assert not calls and not toasts


def test_a_failed_copy_keeps_the_drive_mounted(qtbot, lib, tmp_path, monkeypatch):  # noqa: F811
    real, calls = usb._hash_file, []
    monkeypatch.setattr(usb, "_hash_file", lambda p, c: (real(p, c)[0], "0" * 32))
    p = _eject_panel(qtbot, lib, tmp_path, DRIVES[0], lambda r: calls.append(r) or True, [])
    _go(qtbot, p, monkeypatch)
    assert not calls and len(p.state["result"].mismatched) == 3


def test_the_eject_checkbox_only_exists_for_removable_drives(qtbot, lib, tmp_path):  # noqa: F811
    from moum_player.ui.widgets import CheckBox

    ctx = ExportContext(tracks=list(lib["data"].tracks), deck_db=lib["db"], roots=[str(lib["music"])])
    texts = lambda p: [c.text() for c in p.findChildren(CheckBox)]  # noqa: E731
    p = ExportPanel([dict(DRIVES[0], eject=False), DRIVES[2]], 3, 3.0, [], ctx=ctx)
    qtbot.addWidget(p)
    assert "Verify files after copying" in texts(p) and "Eject when finished" not in texts(p)
    p2 = ExportPanel(DRIVES, 3, 3.0, [], ctx=ctx)
    qtbot.addWidget(p2)
    assert "Eject when finished" in texts(p2)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows drive types")
def test_platform_helpers_never_touch_a_folder(tmp_path, monkeypatch):
    from moum_player.platform import eject as ej

    monkeypatch.setattr(ej, "_drive_type", lambda letter: 2)
    assert ej.drive_kind(str(tmp_path)) == "removable" and ej.is_ejectable(str(tmp_path))
    assert ej.drive_kind("\\\\server\\share\\x") == "network" and ej.drive_letter("\\\\server\\share") == ""
    assert ej.eject_volume("\\\\server\\share\\x") == "failed"          # no drive letter: nothing is attempted


# ---- Japanese ----------------------------------------------------------------------------------------------------------
def test_japanese_strings():
    i18n.set_language("ja")
    try:
        for t in ("Default destination", "Default purpose", "Verify files after copying", "Eject when finished",
                  "Export again…", "Ejecting the drive", "Verifying copied files"):
            assert i18n.tr(t) != t, t
        assert i18n.trn("{n:,} song verified.", "{n:,} songs verified.", 1234) == "1,234曲を確認しました。"
        assert "一致せず" in i18n.tr("{n} files did not match their originals after copying, even after a second try, "
                                    "and were not kept: {names}", n=2, names="a.flac")
        for t in ("Export library opens with this destination selected. You can still choose another one for each export.",
                  "Reads every copied file back from the drive, past Windows' file cache when the drive allows it, and "
                  "compares it with the original (size and checksum). A file that differs is copied again once. "
                  "This makes exports slower."):
            assert i18n.tr(t) != t
    finally:
        i18n.set_language("en")


# ---- eject states (every Windows call is a fake) ------------------------------------------------------------------------
BS = chr(92)
win_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows eject path")
E = "E:\\"


def _steps(monkeypatch, dismounted=False, lock_err=0, devinst=7, chain=(7, 3), requests=()):
    from moum_player.platform import eject as ej

    asked = []
    answers = list(requests)
    monkeypatch.setattr(ej, "_flush_and_dismount", lambda letter, a, p: (dismounted, lock_err))
    monkeypatch.setattr(ej, "_device_number", lambda path: (7, 1))
    monkeypatch.setattr(ej, "_find_disk_devinst", lambda n: devinst)
    monkeypatch.setattr(ej, "_eject_candidates", lambda d: list(chain))
    monkeypatch.setattr(ej, "_request_eject", lambda inst: asked.append(inst) or answers.pop(0))
    return ej, asked


@win_only
def test_eject_ejected(monkeypatch):
    ej, asked = _steps(monkeypatch, dismounted=True, requests=[(0, "")])
    r = ej.eject_volume(E)
    assert r == "ejected" == ej.EJECTED and asked == [7]


@win_only
def test_eject_walks_up_to_the_removable_parent(monkeypatch):
    ej, asked = _steps(monkeypatch, requests=[(0x0D, ""), (0, "")])      # the disk node refuses oddly, its parent ejects
    assert ej.eject_volume(E) == "ejected" and asked == [7, 3]


def _tree(monkeypatch, nodes, parents):
    """nodes: {inst: dict(removable, id, service, compat)}; parents: {inst: parent}. Every Windows call is a fake."""
    from moum_player.platform import eject as ej

    visited = []

    def get(inst, key, default):
        visited.append(inst)
        return nodes[inst].get(key, default)
    monkeypatch.setattr(ej, "_is_removable_node", lambda i: get(i, "removable", False))
    monkeypatch.setattr(ej, "_node_id", lambda i: get(i, "id", f"USB{BS}VID_1&PID_2{BS}X"))
    monkeypatch.setattr(ej, "_node_service", lambda i: get(i, "service", ""))
    monkeypatch.setattr(ej, "_node_compatible_ids", lambda i: get(i, "compat", []))
    monkeypatch.setattr(ej, "_parent", lambda i: parents.get(i))
    return ej, visited


@win_only
def test_candidates_are_the_disk_and_the_usb_device(monkeypatch):
    nodes = {10: {"removable": True}, 11: {"removable": True}, 12: {"removable": True, "service": "usbhub"}}
    ej, _ = _tree(monkeypatch, nodes, {10: 11, 11: 12})
    assert ej._eject_candidates(10) == [10, 11]                             # the disk, then its parent - not what is above


@win_only
def test_a_hub_above_a_plain_chain_is_never_a_candidate(monkeypatch):
    nodes = {10: {}, 11: {}, 12: {}, 13: {"removable": True, "service": "usbhub"}}       # disk F, plain F, usb device F, hub T
    ej, _ = _tree(monkeypatch, nodes, {10: 11, 11: 12, 12: 13})
    assert ej._eject_candidates(10) == []


@win_only
@pytest.mark.parametrize("service", ["usbhub", "USBHUB3", "Usbhub3", "iusb3hub", "USBXHCI", "usbehci", "usbohci", "usbuhci"])
def test_a_hub_or_controller_service_is_excluded(monkeypatch, service):
    nodes = {10: {}, 11: {"removable": True, "service": service}}
    ej, _ = _tree(monkeypatch, nodes, {10: 11})
    assert ej._eject_candidates(10) == []


@win_only
def test_a_hub_class_in_the_compatible_ids_is_excluded(monkeypatch):
    nodes = {10: {}, 11: {"removable": True, "compat": [f"USB{BS}Class_09&SubClass_00", f"USB{BS}Class_09"]}}
    ej, _ = _tree(monkeypatch, nodes, {10: 11})
    assert ej._eject_candidates(10) == []


@win_only
def test_a_pci_node_is_excluded(monkeypatch):
    nodes = {10: {}, 11: {"removable": True, "id": f"PCI{BS}VEN_8086&DEV_1234{BS}3&11583659&0&A0"}}
    ej, _ = _tree(monkeypatch, nodes, {10: 11})
    assert ej._eject_candidates(10) == []


@win_only
def test_the_composite_device_case_is_allowed_one_level_further(monkeypatch):
    nodes = {10: {}, 11: {"id": f"USB{BS}VID_1&PID_2&MI_00{BS}6&1"}, 12: {"removable": True},
             13: {"removable": True, "service": "usbhub"}}
    ej, visited = _tree(monkeypatch, nodes, {10: 11, 11: 12, 12: 13})
    assert ej._eject_candidates(10) == [12] and 13 not in visited


@win_only
def test_the_walk_is_never_deeper_than_three_nodes(monkeypatch):
    ids = {i: {"id": f"USB{BS}VID_1&PID_2&MI_00{BS}x"} for i in range(10, 16)}              # every node looks like an interface
    ej, visited = _tree(monkeypatch, ids, {i: i + 1 for i in range(10, 15)})
    assert ej._eject_candidates(10) == []
    assert set(visited) <= {10, 11, 12}


@win_only
def test_capability_lookup_asks_for_the_right_property_and_bit(monkeypatch):
    import ctypes

    from moum_player.platform import eject as ej

    asked = []

    class C:
        @staticmethod
        def CM_Get_DevNode_Registry_PropertyW(inst, prop, kind, buf, size, flags):
            asked.append(prop)
            ctypes.cast(buf, ctypes.POINTER(ctypes.c_ulong))[0] = {1: 0x4, 2: 0x80}[inst]
            return 0
    monkeypatch.setattr(ej, "_libs", lambda: (None, None, C()))
    assert ej.CM_DRP_CAPABILITIES == 0x10 and ej.CM_DEVCAP_REMOVABLE == 0x4
    assert ej._is_removable_node(1) and not ej._is_removable_node(2) and asked == [0x10, 0x10]


@win_only
def test_eject_veto_is_in_use_with_the_name(monkeypatch):
    ej, asked = _steps(monkeypatch, dismounted=True, requests=[(0x17, "explorer.exe")])
    r = ej.eject_volume(E)
    assert r == "in_use" and r.detail == "explorer.exe" and asked == [7]      # no second try, no pretending


@win_only
def test_eject_written_but_not_detached(monkeypatch):
    ej, _ = _steps(monkeypatch, dismounted=True, chain=())                  # flushed + dismounted, no removable node
    assert ej.eject_volume(E) == "written"
    ej, _ = _steps(monkeypatch, dismounted=True, requests=[(0x33, "")])     # Windows says no, but the data is safe
    assert ej.eject_volume(E) == "written"


@win_only
def test_eject_access_denied_versus_in_use(monkeypatch):
    ej, _ = _steps(monkeypatch, requests=[(0x33, "")])                        # not dismounted, Windows says access denied
    assert ej.eject_volume(E) == "denied"
    ej, _ = _steps(monkeypatch, lock_err=5, devinst=None)                     # a standard user cannot lock the volume
    assert ej.eject_volume(E) == "denied"
    for err in (32, 33, 170):
        ej, _ = _steps(monkeypatch, lock_err=err, devinst=None)               # the volume is in use
        assert ej.eject_volume(E) == "in_use"
    ej, _ = _steps(monkeypatch, lock_err=1117, devinst=None)
    assert ej.eject_volume(E) == "failed"


@win_only
def test_eject_never_raises_and_needs_a_drive_letter(monkeypatch):
    ej, _ = _steps(monkeypatch)

    def gone(*a):
        raise OSError("gone")
    monkeypatch.setattr(ej, "_flush_and_dismount", gone)
    assert ej.eject_volume(E) == "failed" and ej.eject_volume("\\\\server\\share") == "failed"


@win_only
def test_bus_type_prefers_the_device_descriptor_and_falls_back(monkeypatch):
    from moum_player.platform import eject as ej

    class K:
        @staticmethod
        def CloseHandle(h):
            return True
    monkeypatch.setattr(ej, "_open", lambda path, access=0: 1)
    monkeypatch.setattr(ej, "_libs", lambda: (K(),))
    seen = []

    def fake(table):
        def q(h, pid, off):
            seen.append((pid, off))
            return table[pid]
        return q
    monkeypatch.setattr(ej, "_query_bus", fake({0: 7, 1: 0}))
    assert ej._bus_type("F:") == 7 and seen == [(0, 28)]                      # UASP / USB: the device says it
    seen.clear()
    monkeypatch.setattr(ej, "_query_bus", fake({0: 0, 1: 7}))
    assert ej._bus_type("F:") == 7 and seen == [(0, 28), (1, 24)]             # else the adapter descriptor
    monkeypatch.setattr(ej, "_query_bus", fake({0: 11, 1: 11}))               # SATA
    assert ej._bus_type("F:") == 11


WRITTEN = "Everything is written to EXT. Use Safely Remove Hardware before unplugging it."
DENIED = "The drive could not be ejected because Windows did not allow it. Use Safely Remove Hardware before unplugging it."
BUSY = "The drive could not be ejected. Another app may be using it."
NEUTRAL = "The drive could not be ejected. Use Safely Remove Hardware before unplugging it."


@pytest.mark.parametrize("state,expect", [("written", WRITTEN), ("denied", DENIED), ("in_use", BUSY), ("failed", NEUTRAL)])
def test_each_eject_state_has_its_own_toast(qtbot, lib, tmp_path, monkeypatch, state, expect):
    toasts = []
    p = _eject_panel(qtbot, lib, tmp_path, dict(DRIVES[1], name="EXT"), lambda root: state, toasts)
    _go(qtbot, p, monkeypatch)
    res = p.state["result"]
    assert res.copied == 3 and res.eject_state == state and not res.ejected and toasts == [expect]
    assert expect in _labels(p)                                              # the same words on the result screen


def test_eject_texts_in_japanese():
    from moum_player.ui.export_panel import eject_message

    i18n.set_language("ja")
    try:
        w = eject_message("written", "EXT")
        assert w.startswith("EXT への書き出しは完了しています") and "ハードウェアを安全に取り外して" in w
        d = eject_message("denied")
        assert "Windows が許可しませんでした" in d and "ハードウェアを安全に取り外して" in d
        assert eject_message("in_use") == "ドライブを取り出せませんでした。ほかのアプリが使用中の可能性があります。"
        f = eject_message("failed")
        assert f.startswith("ドライブを取り出せませんでした。") and "使用中" not in f and "ハードウェアを安全に取り外して" in f
        assert eject_message("ejected") == ""
    finally:
        i18n.set_language("en")


def test_an_ejected_state_has_no_toast(qtbot, lib, tmp_path, monkeypatch):
    toasts = []
    p = _eject_panel(qtbot, lib, tmp_path, DRIVES[1], lambda root: "ejected", toasts)
    _go(qtbot, p, monkeypatch)
    assert p.state["ejected"] and not toasts


# ---- the read-back past the OS cache -------------------------------------------------------------------------------------
def _labels(p):
    from PySide6.QtWidgets import QLabel
    return [w.text() for w in p.findChildren(QLabel)]


def _export_done(qtbot, lib, tmp_path, monkeypatch, uncached):
    if uncached:
        monkeypatch.setattr(usb, "_hash_uncached", lambda path, cancel: usb._hash_file(path, cancel))
    ctx = ExportContext(tracks=list(lib["data"].tracks), playlists=list(lib["data"].playlists), deck_db=lib["db"],
                        roots=[str(lib["music"])], defaults={"verify": True, "eject": False})
    p = ExportPanel([DRIVES[2]], len(ctx.tracks), 3.0, [], ctx=ctx)
    qtbot.addWidget(p)
    p.state.update(dest="folder", folder=str(tmp_path / "out"))
    p.rebuild()
    _go(qtbot, p, monkeypatch)
    return p


def test_songs_verified_is_said_only_for_an_uncached_read(qtbot, lib, tmp_path, monkeypatch):
    p = _export_done(qtbot, lib, tmp_path, monkeypatch, uncached=True)
    res = p.state["result"]
    assert res.verified == 3 and res.verified_uncached == 3
    assert "3 songs verified." in _labels(p) and not any("checked against" in t for t in _labels(p))


def test_a_cached_read_says_checked_not_verified(qtbot, lib, tmp_path, monkeypatch):
    p = _export_done(qtbot, lib, tmp_path, monkeypatch, uncached=False)
    res = p.state["result"]
    assert res.verified == 3 and res.verified_uncached == 0
    assert "3 copies checked against the originals." in _labels(p) and not any("verified." in t for t in _labels(p))
    i18n.set_language("ja")
    try:
        assert i18n.trn("{n:,} copy checked against the original.", "{n:,} copies checked against the originals.", 3) \
            == "3件のコピーを元のファイルと照合しました。"
        assert i18n.tr("Reads every copied file back from the drive, past Windows' file cache when the drive allows it, and "
                       "compares it with the original (size and checksum). A file that differs is copied again once. "
                       "This makes exports slower."
                       ).startswith("コピーしたファイルをドライブから")
    finally:
        i18n.set_language("en")


def test_the_uncached_read_failing_falls_back_to_the_cached_one(lib, tmp_path, monkeypatch):
    from moum_player.platform import uncached

    class K:
        def CreateFileW(self, *a):
            return 5

        def ReadFile(self, *a):
            return 0                                                     # the drive refuses unbuffered reads

        def CloseHandle(self, h):
            return 1
    monkeypatch.undo()                                                   # the autouse fake off: the real _hash_uncached
    monkeypatch.setattr(uncached, "_kernel", lambda: K())
    monkeypatch.setattr(uncached.sys, "platform", "win32")
    res, drive, _ = _run(lib, tmp_path)
    assert res.copied == 3 and res.verified == 3 and res.verified_uncached == 0 and not res.failed


@win_only
def test_the_uncached_read_matches_a_normal_hash_and_can_be_cancelled(tmp_path):
    import hashlib

    from moum_player.platform import uncached

    f = tmp_path / "big.bin"
    data = bytes(range(256)) * 4096 * 2 + b"tail-not-a-sector-multiple"     # 2 MiB + a few bytes
    f.write_bytes(data)
    got = uncached.hash_file(f, lambda: hashlib.blake2b(digest_size=16), lambda: None, usb.CHUNK)
    if got is None:
        pytest.skip("this temp drive does not allow unbuffered reads")
    assert got == (len(data), hashlib.blake2b(data, digest_size=16).hexdigest())
    calls = []

    def stop():
        calls.append(1)
        if len(calls) > 1:
            raise usb.Cancelled()
    with pytest.raises(usb.Cancelled):
        uncached.hash_file(f, lambda: hashlib.blake2b(digest_size=16), stop, usb.CHUNK)


def test_the_uncached_read_is_not_attempted_off_windows(tmp_path, monkeypatch):
    from moum_player.platform import uncached

    monkeypatch.setattr(uncached.sys, "platform", "linux")
    (tmp_path / "x").write_bytes(b"abc")
    assert uncached.hash_file(tmp_path / "x", lambda: None, lambda: None, 4096) is None
