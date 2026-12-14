"""The review's security points S3, S4, S6, S7 (S1 is in test_ffmpeg_setup.py)."""
from __future__ import annotations

import os
import sqlite3
import stat
import sys
import urllib.request

import pytest

from moum_player.library import online_lookup as ol
from moum_player.library.online_lookup import OfflineError
from moum_player.platform import sysexe


# ---- S3: a redirect away from https is refused before it is opened ------------------------------------------------
def test_redirect_to_http_is_refused():
    h = ol._HttpsOnlyRedirect()
    req = urllib.request.Request("https://musicbrainz.org/ws/2/x")
    for bad in ("http://musicbrainz.org/ws/2/x", "ftp://example.org/x", "file:///etc/passwd"):
        with pytest.raises(OfflineError, match="only https"):
            h.redirect_request(req, None, 302, "Found", {}, bad)
    assert h.redirect_request(req, None, 302, "Found", {}, "https://musicbrainz.org/ws/2/y") is not None


def test_an_answer_that_arrived_over_http_is_not_read(monkeypatch):
    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def geturl(self):
            return "http://example.org/x"

        def read(self, n=-1):
            raise AssertionError("must not be read")

    monkeypatch.setattr(ol, "_urlopen", lambda req, timeout=0, context=None: Resp())
    with pytest.raises(OfflineError, match="only https"):
        ol.Fetcher().get_json("https://example.org/x")


# ---- S4: covers only from the services asked; ids from answers are checked -----------------------------------------
@pytest.mark.parametrize("url,ok", [
    ("https://is1-ssl.mzstatic.com/image/thumb/a/600x600bb.jpg", True),
    ("https://e-cdns-images.dzcdn.net/images/cover/x/1000x1000.jpg", True),
    ("https://coverartarchive.org/release/abc/front-1200", True),
    ("https://ia800300.us.archive.org/x.jpg", True),
    ("http://is1-ssl.mzstatic.com/x.jpg", False),
    ("https://192.168.1.1/admin.jpg", False),
    ("https://localhost/x.jpg", False),
    ("https://evilmzstatic.com/x.jpg", False),
    ("https://mzstatic.com.evil.example/x.jpg", False),
])
def test_image_hosts(url, ok):
    assert ol.image_host_ok(url) is ok


def test_get_bytes_never_connects_for_another_host(monkeypatch):
    monkeypatch.setattr(ol, "_urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("connected")))
    f = ol.Fetcher()
    for call in (f.get_bytes, f.get_head):
        with pytest.raises(OfflineError):
            call("https://10.0.0.5/cover.jpg")


def test_ids_that_go_into_addresses():
    assert ol.numeric_id(302127) == "302127" and ol.numeric_id("302127") == "302127"
    for bad in ("12/../../x", "1?x=1", "", None, True, 1.5, "١٢"):
        assert ol.numeric_id(bad) is None
    assert ol.mbid("76df3287-6cda-33eb-8e9a-044b5e15ffdd") == "76df3287-6cda-33eb-8e9a-044b5e15ffdd"
    for bad in ("../x", "a/b", "a?b", "", None, 5):
        assert ol.mbid(bad) is None


# ---- S6: programs are started by their full path ------------------------------------------------------------------
def test_windows_programs_come_from_the_windows_folder(monkeypatch):
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    assert sysexe.powershell().replace("/", "\\").lower() == r"c:\windows\system32\windowspowershell\v1.0\powershell.exe"
    assert sysexe.explorer().replace("/", "\\").lower() == r"c:\windows\explorer.exe"


@pytest.mark.skipif(sys.platform == "win32", reason="the executable bit is a POSIX notion")
def test_which_skips_the_current_folder_and_relative_entries(tmp_path, monkeypatch):
    here, real = tmp_path / "here", tmp_path / "bin"
    here.mkdir()
    real.mkdir()
    for d in (here, real):
        p = d / "ffmpeg"
        p.write_text("#!/bin/sh\n")
        p.chmod(p.stat().st_mode | stat.S_IXUSR)
    monkeypatch.chdir(here)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", "here", str(real)]))
    assert sysexe.which("ffmpeg") == str(real / "ffmpeg")
    monkeypatch.setenv("PATH", ".")
    assert sysexe.which("ffmpeg") is None


# ---- S7: a drive's deck library with a trigger deck does not make is not written ------------------------------------
pytest.importorskip("mutagen")


def test_drive_library_with_an_unknown_trigger_is_left_alone(tmp_path):
    from moum_player.library import export_deck_usb as usb
    from moum_player.library.export_common import DeckExtras

    sys.path.insert(0, os.path.dirname(__file__))
    from test_deck_answer02 import _lib3

    _db, ts, ex = _lib3(tmp_path)
    drive = tmp_path / "USB"
    usb.run(usb.plan(ts, drive, "deck", "add"), [], ex, usb.Options())      # a normal drive first
    store = usb.store_path(drive)
    con = sqlite3.connect(store)
    with con:
        con.execute("CREATE TABLE IF NOT EXISTS loot (x TEXT)")
        con.execute("CREATE TRIGGER grab AFTER INSERT ON tracks BEGIN INSERT INTO loot VALUES (new.path); END")
    con.close()
    before = store.read_bytes()
    files_before = sorted(p.name for p in drive.rglob("*"))
    with pytest.raises(usb.UnknownTrigger, match="grab"):
        usb.run(usb.plan(ts, drive, "deck", "mirror"), [], ex, usb.Options())
    assert store.read_bytes() == before and sorted(p.name for p in drive.rglob("*")) == files_before
    # a trigger that the PC's own deck schema has is fine
    trig = "CREATE TRIGGER grab AFTER INSERT ON tracks BEGIN INSERT INTO loot VALUES (new.path); END"
    ex2 = DeckExtras(**{**ex.__dict__, "schema_sql": list(ex.schema_sql) + [trig]})
    usb.run(usb.plan(ts, drive, "deck", "add"), [], ex2, usb.Options())


# ---- S5: a Library.xml that points at another computer is not followed unasked --------------------------------------
def test_network_locations_are_recognised():
    from moum_player.library.itunes_xml import is_network_location as net
    assert net("file://server/share/a.mp3") and net("file:////server/share/a.mp3")
    assert net("file:///%5C%5Cserver%5Cshare%5Ca.mp3") and net("file:///%5C/server/a.mp3")
    assert not net("file:///C:/Users/me/a.mp3") and not net("file://localhost/C:/Music/a.mp3")
    assert not net("file:///Users/me/Music/a%23b.mp3") and not net("https://example.org/a.mp3") and not net(None)


def test_itunes_songs_on_another_computer_are_counted_not_opened(tmp_path, monkeypatch):
    import plistlib
    from pathlib import Path

    from moum_player.library import itunes_xml

    local = tmp_path / "a.flac"
    local.write_bytes(b"x")
    xml = tmp_path / "Library.xml"
    tracks = {"1": {"Location": local.resolve().as_uri(), "Name": "Here"},
              "2": {"Location": "file://evil-host/share/b.flac", "Name": "There"},
              "3": {"Location": "file:///%5C%5Cevil-host%5Cshare%5Cc.flac", "Name": "There too"}}
    with open(xml, "wb") as f:
        plistlib.dump({"Tracks": tracks, "Music Folder": "file://evil-host/share/"}, f)
    looked: list[str] = []
    real = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: looked.append(str(self)) or real(self))

    lib = itunes_xml.parse_itunes_library(xml)
    assert [t.title for t in lib.tracks] == ["Here"] and lib.network == 2 and lib.music_folder is None
    assert not any("evil-host" in p for p in looked)

    looked.clear()
    lib = itunes_xml.parse_itunes_library(xml, include_network=True)         # only after the person said so
    assert lib.network == 0 and any("evil-host" in p for p in looked) and lib.music_folder is not None


# ---- S8: tag text, paths and error messages are never drawn as HTML -------------------------------------------------
def test_tooltips_show_markup_as_text(qapp):
    from PySide6.QtWidgets import QLabel

    from moum_player.ui.widgets import plain_tip

    assert plain_tip("Plain title") == "Plain title" and plain_tip("Tom & Jerry") == "Tom & Jerry"
    assert plain_tip("") == "" and plain_tip(None) == ""
    shown = plain_tip('<img src="file:///C:/x.png"><b>Song</b>\nline 2')
    assert "<b>" not in shown and "&lt;b&gt;Song&lt;/b&gt;" in shown and "<br>" in shown
    lab = QLabel()
    lab.setText(shown)                       # what Qt would draw: the characters, not the markup
    assert "Song" in lab.text()


def test_labels_with_outside_text_are_plain(qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    from moum_player.ui import (cd_import_window, convert_window, edit_dialog, export_panel, ffmpeg_panel,
                                import_panel, library_page, settings_panel)
    from moum_player.ui.widgets import Banner, Toast

    bad = "<b>Hidden</b> title"
    labels = [cd_import_window._wrap(bad), convert_window._wrap(bad), edit_dialog._note(bad), export_panel.note(bad),
              ffmpeg_panel._wrap(bad), import_panel._wrap(bad), library_page._para(bad), settings_panel._wrap(bad)]
    host = QWidget()
    qtbot.addWidget(host)
    labels += [Toast(host).label, Banner(host).label]
    for lab in labels:
        assert lab.textFormat() == Qt.TextFormat.PlainText
