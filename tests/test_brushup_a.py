"""Brush-up A items (audit 2026-12-10): regression tests. Offscreen Qt, tmp / synthetic data only."""
import threading

import pytest
from PySide6.QtWidgets import QApplication

from moum_player.library import tag_writer as tw
from test_ui_u2 import build, lib  # noqa: F401  (fixtures of the u2 window tests)


# ---- A1: closing the write-tags panel while it scans must not recurse --------------------------------------------
def test_a1_close_while_scanning_does_not_recurse(qtbot, lib, monkeypatch):
    pytest.importorskip("mutagen")
    gate = threading.Event()

    def slow(t):
        gate.wait(5)
        return {}

    monkeypatch.setattr(tw, "diff_for_track", slow)
    win = build(qtbot)
    panel = win.open_write_tags()
    assert panel is not None and panel.state == "scanning"
    win.close_overlay()                                   # Esc / click outside: used to raise RecursionError
    assert win.overlay is None
    win.close_overlay()                                   # idempotent
    gate.set()
    win.wait_jobs()
    QApplication.processEvents()
    assert win.overlay is None
    win.close()


def test_a1_cancel_button_while_scanning_closes(qtbot, lib, monkeypatch):
    pytest.importorskip("mutagen")
    gate = threading.Event()
    monkeypatch.setattr(tw, "diff_for_track", lambda t: (gate.wait(5), {})[1])
    win = build(qtbot)
    panel = win.open_write_tags()
    panel.cancel_btn.click()
    assert win.overlay is None
    gate.set()
    win.wait_jobs()
    win.close()


# ---- A2: the cover finder rows keep a readable text column ---------------------------------------------------------
@pytest.mark.parametrize("size", [(1920, 1080), (1280, 800)])
def test_a2_cover_rows_have_a_wide_text_column(qtbot, lib, size):
    from moum_player.library.cover_fetch import AlbumNeed

    win = build(qtbot, size=size)
    long_name = "A very long album name that certainly does not fit in one single line of the panel " * 2
    needs = [AlbumNeed("k1", long_name, "Some Artist " * 12), AlbumNeed("k2", "Short", "Me")]
    from moum_player.ui.online_panels import CoverPanel

    panel = CoverPanel(needs, online=True, allow_toggle=False)
    win._open_overlay(panel, "Find missing covers")
    QApplication.processEvents()
    rows = panel.rows
    assert len(rows) == 2
    for r in rows:
        assert r.title.width() >= 200 and r.artist.width() >= 200 if r.artist.isVisible() else r.title.width() >= 200
        assert r.art.mapTo(r, r.art.rect().topLeft()).x() < 20            # the picture sits at the left edge
        assert r.sub.width() >= 200
    assert rows[0].toolTip().startswith("A very long album name")        # the full name stays reachable
    assert rows[0].title.sizeHint().width() > rows[0].title.width()      # ... because the visible line is elided
    win.close_overlay()
    win.close()


# ---- A3: the buttons stay in view on a short window (also at 125%) ------------------------------------------------
def _inside(win, w) -> bool:
    r = w.rect()
    tl, br = w.mapTo(win, r.topLeft()), w.mapTo(win, r.bottomRight())
    return w.isVisible() and 0 <= tl.y() and br.y() <= win.height() and 0 <= tl.x() and br.x() <= win.width()


@pytest.mark.parametrize("zoom", [100, 125])
def test_a3_edit_and_export_buttons_visible_on_1280x800(qtbot, lib, zoom, monkeypatch):
    from moum_player.ui import export_panel

    monkeypatch.setattr(export_panel, "mounted_drives", lambda: [
        {"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": ""}])
    win = build(qtbot, size=(1280, 800))
    if zoom != 100:
        win.set_zoom(zoom)
        win.resize(1280, 800)
        QApplication.processEvents()
    from test_ui_u2 import track

    win.edit_track(track(win, "Song 0"))
    QApplication.processEvents()
    p = win.overlay.panel
    assert _inside(win, p.save_btn) and _inside(win, p.cancel_btn)
    p.scroll.verticalScrollBar().setValue(p.scroll.verticalScrollBar().maximum())     # the middle scrolls
    assert _inside(win, p.save_btn)
    win.close_overlay()
    from moum_player.library.cache import album_key

    win.edit_album(album_key(win.albums()[0].tracks[0]))
    QApplication.processEvents()
    p = win.overlay.panel
    assert _inside(win, p.save_btn)
    win.close_overlay()
    win.open_export()
    QApplication.processEvents()
    QApplication.processEvents()
    p = win.overlay.panel
    assert p.export_btn is not None and _inside(win, p.export_btn) and _inside(win, p.cancel_btn)
    win.close_overlay()
    if zoom != 100:
        win.set_zoom(100)
    win.close()


# ---- A4: the sidebar list scrolls and shows a bar; the pills stay pinned below it -----------------------------------
@pytest.mark.parametrize("zoom", [100, 125])
def test_a4_sidebar_scrolls_with_a_visible_bar_and_pinned_pills(qtbot, lib, zoom):
    from PySide6.QtCore import Qt

    win = build(qtbot, size=(1280, 800))
    win.set_setting("sources_show_empty", True)          # every source row, so the list is longer than the room
    QApplication.processEvents()
    if zoom != 100:
        win.set_zoom(zoom)
        win.resize(1280, 800)
        QApplication.processEvents()
    sb = win.sidebar
    sc = sb.scroll
    assert sc.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    bar = sc.verticalScrollBar()
    assert bar.maximum() > 0 and bar.isVisible()                       # more rows than room: the bar says so
    assert sc.geometry().bottom() < sb.db.geometry().top()             # the pills are not over the list
    bar.setValue(bar.maximum())
    QApplication.processEvents()
    last = [r for r in sb.src_rows.values() if r.isVisible()][-1]
    pos = last.mapTo(sb, last.rect().bottomLeft()).y()
    assert pos <= sb.db.geometry().top()                               # the last row can be scrolled fully into view
    if zoom != 100:
        win.set_zoom(100)
    win.close()


# ---- A5: switching view empties the search box AND redraws its hint / clear button ----------------------------------
def test_a5_search_box_state_follows_programmatic_clear(qtbot, lib):
    win = build(qtbot)
    box = win.page.search_box
    win.search.setText("sun")
    win._search_timer.stop()
    assert box.clear_btn.isVisibleTo(box) and not box.badge.isVisibleTo(box)
    win.set_view("albums")
    assert win.search.text() == ""
    assert not box.clear_btn.isVisibleTo(box) and box.badge.isVisibleTo(box)
    win.search.setText("sun")
    win.open_playlist(1)
    assert win.search.text() == "" and box.badge.isVisibleTo(box) and not box.clear_btn.isVisibleTo(box)
    win.search.setText("sun")
    win.open_source("bandcamp")
    assert box.badge.isVisibleTo(box) and not box.clear_btn.isVisibleTo(box)
    win.close()


# ---- A6: Up next shows what follows on its own, apart from the songs added by hand --------------------------------
def test_a6_up_next_lists_the_implicit_continuation(qtbot, lib):
    win = build(qtbot)
    qp = win.queue_panel
    win.set_view("songs")
    tracks = win.current_tracks()
    win._play_from(tracks, 0)
    n_rest = len(win.engine.queue.upcoming())
    assert n_rest == len(tracks) - 1 > 0
    assert qp.list.qmodel.rows == []                                    # nothing was added by hand ...
    assert "Nothing added yet" in qp.empty.text() and qp.empty.isVisible()
    assert qp.after.isVisibleTo(qp)                                     # ... but the list goes on, and it says so
    assert f"{n_rest} songs" in qp.after_head.text() and "Then playing" in qp.after_head.text()
    assert len(qp.after_rows) == qp.AFTER_ROWS
    assert str(n_rest - qp.AFTER_ROWS) in qp.after_more.text()           # honest: the rest is counted, not hidden
    assert tracks[1].display_title in qp.after_rows[0].text()
    # added songs are listed on their own; the continuation no longer counts them
    win._enqueue([tracks[7]], next_up=True)
    assert [r["title"] for r in qp.list.qmodel.rows] == [tracks[7].display_title]
    assert f"{n_rest} songs" in qp.after_head.text()                    # n_rest + 1 queued - 1 added = unchanged
    assert tracks[7].display_title not in " ".join(w.text() for w in qp.after_rows)
    win.clear_up_next()
    # at the end of the list nothing follows: the old empty text, no "Then playing"
    win.engine.play_index(len(win.engine.queue.items) - 1)
    win._refresh_queue()
    assert not qp.after.isVisibleTo(qp) and "The queue is empty" in qp.empty.text()
    win.set_language("ja")
    win._refresh_queue()
    win.close()


# ---- A7: network errors become short messages; the raw text goes to the log ----------------------------------------
@pytest.mark.parametrize("raw, en", [
    ("timed out", "did not answer in time"),
    ("The read operation timed out", "did not answer in time"),
    ("[Errno 11001] getaddrinfo failed", "No internet connection"),
    ("network disabled in audit", "No internet connection"),
    ("[Errno 111] Connection refused", "refused the connection"),
    ("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed (_ssl.c:1006)", "secure connection"),
    ("503 Service Unavailable", "busy right now"),
    ("429 Too Many Requests", "Too many requests"),
    ("404 Not Found", "nothing for this"),
    ("500 Internal Server Error", "problem right now"),
    ("unexpected answer", "could not be used"),
    ("something odd happened", "did not answer as expected"),
])
def test_a7_friendly_messages(raw, en, caplog):
    from moum_player.ui import i18n
    from moum_player.ui.net_errors import friendly

    with caplog.at_level("WARNING"):
        msg = friendly(raw)
    assert en in msg and raw not in msg and "Errno" not in msg
    assert raw in caplog.text                                   # the technical text is logged instead
    i18n.set_language("ja")
    try:
        ja = friendly(raw)
        assert ja != msg and raw not in ja and not any(c.isascii() and c.isalpha() for c in ja)
    finally:
        i18n.set_language("en")


def test_a7_lookup_panels_show_no_raw_error_text(qtbot, lib, monkeypatch):
    from moum_player.library.online_lookup import OfflineError
    from moum_player.ui import online_tools

    class Off:
        def get_json(self, *a, **k):
            raise OfflineError("[Errno 11001] getaddrinfo failed")

        get_bytes = get_head = get_data = get_json

    monkeypatch.setattr(online_tools, "FETCHER", lambda: Off())
    win = build(qtbot)
    win.set_view("albums")
    win.open_find_covers()
    online_tools.wait(win)
    panel = win.overlay.panel
    panel.bar.btn.click()
    online_tools.wait(win)
    texts = [panel.bar.status.text()] + [r.sub.text() for r in panel.rows]
    assert any("No internet connection" in t for t in texts)
    assert not any("Errno" in t or "getaddrinfo" in t for t in texts)
    win.close_overlay()
    from moum_player.library.cache import album_key

    p2 = win.open_album_lookup([album_key(win.albums()[0].tracks[0])])
    online_tools.wait(win)
    p2 = win.overlay.panel
    assert "Errno" not in p2.bar.status.text() and "getaddrinfo" not in p2.bar.status.text()
    assert "No internet connection" in p2.bar.status.text()
    win.close()


# ---- A8: the toast sits at the bottom of the Settings window, above its footer; never over a panel's buttons -------
def test_a8_settings_toast_is_anchored_above_the_footer(qtbot, lib):
    win = build(qtbot)
    win.open_settings("advanced")
    sw = win._settings_win
    sw.show()
    sw.resize(800, 800)
    QApplication.processEvents()
    win.show_toast("Could not check for updates.", 60000)
    win._mirror_toast(60000)
    QApplication.processEvents()
    t, foot = sw.toast, sw.panel.foot
    assert t.isVisible()
    pill = t.geometry().adjusted(t._m, t._m, -t._m, -t._m)                   # the visible pill (no shadow margin)
    foot_rect = foot.geometry().translated(sw.panel.geometry().topLeft())
    assert pill.bottom() < foot_rect.top()                                   # above the footer band: its button is free
    assert pill.bottom() > sw.height() - foot_rect.height() - 60              # ... and close to the bottom, not mid-window
    assert abs((pill.center().x()) - sw.width() / 2) < 4
    win.close_settings_window()
    win.close()


def test_a8_toast_keeps_clear_of_an_open_panel(qtbot, lib):
    from test_ui_u2 import track

    for size in ((1920, 1080), (1280, 800)):
        win = build(qtbot, size=size)
        win.edit_track(track(win, "Song 0"))
        QApplication.processEvents()
        win.show_toast("Saved.", 60000)
        QApplication.processEvents()
        t, p = win.toast, win.overlay.panel
        pill = t.geometry().adjusted(t._m, t._m, -t._m, -t._m)
        for b in (p.save_btn, p.cancel_btn):                                 # the buttons are never covered
            br = b.rect().translated(b.mapTo(win.centralWidget(), b.rect().topLeft()))
            assert not pill.intersects(br)
        if size[1] >= 1080:                                                  # room around the panel: fully clear of it
            assert not pill.intersects(win.overlay.panel_rect())
        win.close_overlay()
        win.close()


# ---- A9: Export again repeats the last export (format, destination, options) ---------------------------------------
def _folder_drive():
    return [{"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": ""}]


def _wait_done(qtbot, p):
    assert p.wait()
    qtbot.waitUntil(lambda: p.state["step"] in ("done", "error"), timeout=15000)
    assert p.state["step"] == "done", p.state.get("error")


def test_a9_export_again_repeats_the_last_export(qtbot, lib, tmp_path, monkeypatch):
    from moum_player.ui import export_panel

    monkeypatch.setattr(export_panel, "mounted_drives", _folder_drive)
    win = build(qtbot, size=(1920, 1080))
    act = win.actions_by_name["export_again"]
    win._sync_actions()
    assert not act.isEnabled() and "no earlier export" in act.toolTip().lower()       # nothing to repeat yet
    out = tmp_path / "usb_out"
    out.mkdir()
    win.open_export()
    p = win.overlay.panel
    p.state.update(folder=str(out), verify=False, mode="mirror", layout="keep")
    p.set_value("dest", "folder")
    p.state["incl"]["art"] = False
    p.rebuild()
    assert p.wait_plan() and p.can_export()[0]
    p.start()
    _wait_done(qtbot, p)
    win.close_overlay()
    run = win.settings.get("export_last_run")
    assert run["format"] == "deck" and run["folder"] == str(out) and run["verify"] is False
    assert run["mode"] == "mirror" and run["layout"] == "keep" and run["incl"]["art"] is False
    win._sync_actions()
    assert act.isEnabled()
    # a normal export panel afterwards still opens with its own defaults (Export again does not change them)
    # Export again: straight to the summary, nothing else asked
    marker = out / ".moum_deck" / "library.db"
    assert marker.is_file()
    marker.unlink()
    win.open_export_again()
    p = win.overlay.panel
    assert p.state["step"] == "again" and win.overlay.panel is p
    from PySide6.QtWidgets import QLabel

    shown = " | ".join(w.text() for w in p.findChildren(QLabel))
    assert str(out) in shown.replace("\u200b", "") and "Mirror" in shown and "Same as library" in shown
    assert "Verify files after copying: off" in shown
    assert p.state["format"] == "deck" and p.state["verify"] is False and p.state["mode"] == "mirror"
    assert p.wait_plan()
    QApplication.processEvents()
    assert p.export_btn.isEnabled() and p.export_btn.text() == "Start export"
    p.export_btn.click()                                                     # one button
    _wait_done(qtbot, p)
    assert marker.is_file()                                                  # the same destination was written again
    win.close_overlay()
    # Change… opens the full panel with the last choices filled in
    win.open_export_again()
    p = win.overlay.panel
    p.change_btn.click()
    assert p.state["step"] == "setup" and p.state["folder"] == str(out) and p.state["mode"] == "mirror"
    win.close_overlay()
    # the destination is gone: disabled with a reason, and the command itself refuses politely
    import shutil

    shutil.rmtree(out)
    win._sync_actions()
    assert not act.isEnabled() and "not available" in act.toolTip()
    win.open_export_again()
    assert win.overlay is None
    win.close()


def test_a9_export_again_for_a_file_format_and_a_missing_drive(qtbot, lib, tmp_path, monkeypatch):
    from moum_player.ui import export_panel

    monkeypatch.setattr(export_panel, "mounted_drives", _folder_drive)
    win = build(qtbot)
    win.open_export()
    p = win.overlay.panel
    target = tmp_path / "rb.xml"
    p.state["file_rekordbox"] = str(target)
    p.set_value("format", "rekordbox")
    p.start()
    _wait_done(qtbot, p)
    win.close_overlay()
    assert target.is_file()
    target.unlink()
    win.open_export_again()
    p = win.overlay.panel
    assert p.state["step"] == "again" and p.state["format"] == "rekordbox" and p.export_btn.isEnabled()
    p.export_btn.click()
    _wait_done(qtbot, p)
    assert target.is_file()
    win.close_overlay()
    # a USB drive that is no longer connected
    win.set_setting("export_last_run", {"format": "deck", "dest": "Z:\\", "dest_name": "USB", "scope": "all"})
    win._sync_actions()
    assert not win.actions_by_name["export_again"].isEnabled()
    assert "not connected" in win.actions_by_name["export_again"].toolTip()
    win.close()


# ---- A10: Ctrl R is in a menu; the in-app shortcut list and README section 15 match the real shortcuts -------------
def test_a10_refresh_is_in_the_view_menu_with_ctrl_r(qtbot, lib, monkeypatch):
    """Since the UX review (U-1, U-11) it is Library › Reload the list."""
    win = build(qtbot)
    names = dict(win.MENUS)
    assert "refresh" in names["Library"]
    a = win.actions_by_name["refresh"]
    assert a.text().endswith("\tCtrl R") and a in win.menubar.menus["Library"].actions()
    hits = []
    monkeypatch.setattr(win, "load_library", lambda force=False: hits.append(force))
    a.trigger()
    assert hits == [True]
    win.close()


def test_a10_shortcut_list_covers_every_registered_shortcut(qtbot, lib):
    from moum_player.ui.settings_panel import KEY_ROWS, shortcut_rows

    win = build(qtbot)
    A = win.actions_by_name
    covered = {n for _l, names, _k in KEY_ROWS for n in names}
    for name, a in A.items():
        if a.shortcuts():
            assert name in covered, f"{name} has a shortcut but is not in the keyboard list"
    rows = dict(shortcut_rows(A))
    assert rows["Import CD"] == "Ctrl Shift I" and rows["Reload the list"] == "Ctrl R"
    assert rows["Export library"] == "Ctrl E" and rows["Remove from library"] == "Del"
    # a single-action row follows its action's own key
    A["export"].setText("Export library…\tCtrl X")
    assert dict(shortcut_rows(A))["Export library"] == "Ctrl X"
    A["export"].setText("Export library…\tCtrl E")
    # the Advanced tab shows one item per row
    win.open_settings("advanced")
    from moum_player.ui.settings_panel import _KeyItem

    panel = win._settings_win.panel
    shown = {(i.action, i.key) for i in panel.findChildren(_KeyItem)}
    assert ("Import CD", "Ctrl Shift I") in shown and len(shown) == len(KEY_ROWS)
    win.close_settings_window()
    win.close()


def test_a10_readme_section_15_matches_the_in_app_list(qtbot, lib):
    import re
    from pathlib import Path

    from moum_player.ui.settings_panel import shortcut_rows

    win = build(qtbot)
    app_keys = {k for _l, k in shortcut_rows(win.actions_by_name)}
    text = (Path(__file__).resolve().parents[1] / "README_ja.md").read_text(encoding="utf-8")
    sec = text[text.index("## 15. キーボードショートカット"):text.index("## 16.")]
    readme_keys = {m.group(1).strip() for m in re.finditer(r"^\| ([^|]+?) \| [^|]+\|$", sec, re.M)} - {"キー"}
    assert readme_keys == app_keys
    lib_row = next(l for l in text.splitlines() if l.startswith("| ライブラリ | "))
    assert "一覧を読み直す" in lib_row                                    # the menu table lists it too
    win.close()


# ---- review follow-ups ------------------------------------------------------------------------------------------------
def test_malformed_export_last_run_never_breaks_the_menu(qtbot, lib):
    from moum_player.ui.export_panel import again_problem

    for bad in ({"format": "deck", "file": 5}, {"format": "deck", "incl": "x"}, {"format": "deck", "pls": "abc"},
                {"format": "deck", "scope": "weird"}, {"format": "rekordbox", "file": 3}, {"format": "deck", "dest": 7}):
        assert again_problem(bad, [])                                   # a reason, never an exception
    win = build(qtbot)
    win.set_setting("export_last_run", {"format": "deck", "incl": "x", "file": 9})
    win._sync_actions()
    assert not win.actions_by_name["export_again"].isEnabled()
    win.close()


def test_timeout_10060_is_a_timeout():
    from moum_player.ui.net_errors import friendly

    assert "in time" in friendly("[WinError 10060] A connection attempt failed")


def test_edit_panel_add_source_row_keeps_buttons_in_view(qtbot, lib):
    from test_ui_u2 import track

    win = build(qtbot, size=(1280, 800))
    win.edit_track(track(win, "Song 0"))
    p = win.overlay.panel
    p._show_add(True)
    for _ in range(3):
        QApplication.processEvents()
    assert _inside(win, p.save_btn) and p.add_row.height() >= p.add_edit.sizeHint().height()
    win.close_overlay()
    win.close()


def test_export_choice_keeps_the_scroll_position(qtbot, lib, monkeypatch):
    from moum_player.ui import export_panel

    monkeypatch.setattr(export_panel, "mounted_drives", _folder_drive)
    win = build(qtbot, size=(1280, 800))
    win.open_export()
    p = win.overlay.panel
    bar = p.body_scroll.verticalScrollBar()
    if bar.maximum() == 0:
        pytest.skip("the setup fits this window")
    bar.setValue(bar.maximum())
    y = bar.value()
    p.set_value("mode", "mirror")
    for _ in range(3):
        QApplication.processEvents()
    assert 0 < p.body_scroll.verticalScrollBar().value() <= y          # kept (or clamped), not thrown to the top
    win.close_overlay()
    win.close()


def test_a6_repeat_and_shuffle_refresh_the_list(qtbot, lib):
    win = build(qtbot)
    win.set_view("songs")
    win._play_from(win.current_tracks(), 0)
    qp = win.queue_panel
    assert qp.after.isVisibleTo(qp)
    win.set_repeat("one")
    assert not qp.after.isVisibleTo(qp)                                 # repeat-one: nothing else follows
    win.set_repeat("all")
    assert qp.after.isVisibleTo(qp)
    win.close()
