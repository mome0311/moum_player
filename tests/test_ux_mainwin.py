"""UX review, second part (U-4, U-5, U-6, U-13, U-14, U-15): the queue starts closed and counts its songs,
sources with no songs leave the sidebar, the empty library offers iTunes, one place each for the display size,
the mini player and Settings, the output device as an icon, plain words on the sidebar's foot. Offscreen Qt,
synthetic data in tmp."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from moum_player.settings import Settings
from moum_player.ui.widgets import IconButton
from test_ui_u2 import build, lib, track  # noqa: F401


def pump(n=5):
    for _ in range(n):
        QApplication.processEvents()


def click(w):
    for kind in (QMouseEvent.Type.MouseButtonPress, QMouseEvent.Type.MouseButtonRelease):
        QApplication.sendEvent(w, QMouseEvent(kind, QPointF(w.rect().center()), QPointF(w.mapToGlobal(w.rect().center())),
                                              Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                              Qt.KeyboardModifier.NoModifier))


def test_the_queue_starts_closed_and_opens_when_songs_are_added_if_it_was_left_open(qtbot, lib):
    s = Settings()
    s.set("queue_open", True)                                       # it was open when moum player was closed
    win = build(qtbot, s)
    assert not win.queue_open and not win.queue_panel.isVisible()   # empty at start: closed (U-4)
    assert not win.transport.queue_btn.isChecked() and win.transport.queue_btn.badge == ""
    win._enqueue([track(win, "Song 2"), track(win, "Song 3")], next_up=False)
    pump()
    assert win.queue_open and win.queue_panel.isVisible() and win.transport.queue_btn.isChecked()
    assert win.transport.queue_btn.badge == "2"
    assert win.settings.get("queue_open") is True
    win.clear_up_next()
    assert win.transport.queue_btn.badge == ""


def test_a_queue_left_closed_stays_closed_and_shows_the_number_on_its_button(qtbot, lib):
    s = Settings()
    s.set("queue_open", False)
    win = build(qtbot, s)
    win._enqueue([track(win, "Song 4")], next_up=True)
    pump()
    assert not win.queue_panel.isVisible() and win.transport.queue_btn.badge == "1"
    assert win.transport.queue_btn.accessibleName() == "Queue · 1 song"


def test_sources_with_no_songs_leave_the_sidebar_unless_asked_for(qtbot, lib):
    win = build(qtbot)
    sb = win.sidebar
    keys = list(sb.src_rows)
    assert len(keys) >= 2
    counts = {k: 0 for k in keys}
    sb.set_source_counts(counts)
    pump()
    assert not any(r.isVisible() for r in sb.src_rows.values()) and not sb.src_header.isVisible()
    counts[keys[1]] = 3
    sb.set_source_counts(counts)
    pump()
    assert sb.src_rows[keys[1]].isVisible() and sb.src_header.isVisible()
    assert not sb.src_rows[keys[0]].isVisible()
    win.set_setting("sources_show_empty", True)                    # Settings › Library › Show sources with no songs
    pump()
    assert all(r.isVisible() for r in win.sidebar.src_rows.values())


def test_the_empty_library_offers_folder_files_and_cd(qtbot, lib, monkeypatch):
    """The iTunes import is gone: Add folder… is the main button, Add files… and Import CD… sit beside it."""
    win = build(qtbot)
    e = win.page.empty
    assert not hasattr(e, "import_btn") and not hasattr(e, "itunes_btn")
    assert [b.text() for b in (e.add_btn, e.files_btn, e.cd_btn)] == ["Add folder…", "Add files…", "Import CD…"]
    assert all(b.isEnabled() for b in (e.add_btn, e.files_btn, e.cd_btn)) and "iTunes" not in e.text.text()
    assert "import_itunes" not in win.actions_by_name and not hasattr(win, "import_itunes")
    called = []
    monkeypatch.setattr(win, "add_files", lambda *a: called.append("files"))
    monkeypatch.setattr(win, "open_cd_import", lambda *a: called.append("cd"))
    win._build_shell()                                              # the clicks are wired at build time
    win.page.empty.files_btn.click()
    win.page.empty.cd_btn.click()
    assert called == ["files", "cd"]


def test_one_place_each_for_display_size_mini_player_and_settings(qtbot, lib):
    win = build(qtbot)
    mb, tp, sb = win.menubar, win.transport, win.sidebar
    assert not hasattr(mb, "zoom") and not hasattr(mb, "mini_btn")       # View › zoom, the play bar's mini
    assert not hasattr(tp, "settings_btn") and tp.mini_btn.isVisible()
    assert sb.settings_btn.isVisible() and sb.settings_btn.toolTip() == "Settings (Ctrl ,)"
    sb.settings_btn.click()
    pump()
    assert win._settings_win is not None and win._settings_win.isVisible()
    win.close_settings_window()
    win.set_sidebar_collapsed(True)                                      # still there on the rail
    pump()
    assert win.sidebar.settings_btn.isVisible()


def test_the_output_device_is_an_icon_with_its_name_in_the_tooltip(qtbot, lib):
    win = build(qtbot)
    b = win.transport.device_btn
    assert isinstance(b, IconButton) and not b.text()
    assert b.toolTip().startswith("Output device: ") and win.transport.device_name in b.toolTip()


def test_the_sidebar_foot_says_it_in_plain_words_and_opens_what_it_is_about(qtbot, lib):
    win = build(qtbot)
    db = win.sidebar.db
    assert db.label.startswith("moum deck · ")
    assert win.health_pill.label.startswith("Library check · ")
    click(db)
    pump()
    assert win._settings_win is not None and win._settings_win.panel.section == "deck"
    win.close_settings_window()
    win.set_language("ja")
    pump()
    assert win.sidebar.db.label == "moum deck：つながっています"
    assert win.health_pill.label.startswith("ライブラリの点検：")
    assert win.page.empty.cd_btn.text() == "CD を取り込む…"
    win.set_language("en")


def test_small_points_from_the_first_ux_review(qtbot, lib):
    from moum_player.ui import i18n
    from moum_player.ui.i18n_ja import JA
    from moum_player.ui.mainwin.common import plural

    win = build(qtbot)
    win.show_mini()
    pump()
    keys = [sc.key().toString() for sc in win.mini.shortcuts]
    assert "Ctrl+D" not in keys and "Ctrl+M" in keys           # dark mode has no key any more, in the mini player too
    win.show_full()
    pump()
    assert "Open the Library menu" not in JA                     # an unused label is gone
    i18n.set_language("ja")
    try:
        assert i18n.tr("{shown} of {total}", shown="8", total=plural(48, "song")) == "48曲中 8曲"
    finally:
        i18n.set_language("en")


def test_the_playlists_heading_stays_over_new_playlist(qtbot, lib):
    """Theme 4: one PLAYLISTS section; "New playlist" sits under the heading even with no playlist at all."""
    win = build(qtbot)
    sb = win.sidebar
    pump()
    assert sb.playlist_rows and sb.pl_header.isVisible() and sb.new_pl_row.isVisible()
    sb.set_playlists([])
    pump()
    assert sb.pl_header.isVisible() and sb.new_pl_row.isVisible() and not sb.playlist_rows


def test_small_points_from_the_second_ux_review(qtbot, lib):
    """Review of UX 2: one word for the library check, the queue's spoken name, a source being looked at stays at
    0 songs, and Tab reaches the sidebar's foot."""
    from moum_player.ui import i18n_ja
    for k in ("Checking the library. Nothing is changed.", "Library check: nothing to look at.",
              "Library check: {n} things to look at."):
        assert "点検" in i18n_ja.JA[k] and "確認" not in i18n_ja.JA[k], k
    win = build(qtbot)
    win._enqueue([track(win, "Song 2"), track(win, "Song 3")], next_up=True)
    pump()
    assert win.transport.queue_btn.accessibleName() in ("Queue · 2 songs", "Queue")
    sb = win.sidebar
    key = list(sb.src_rows)[0]
    sb.set_source_counts({key: 2})
    win.filter = ("src", key)
    win._select_sidebar()
    sb.set_source_counts({key: 0})                                # its last song was taken out
    pump()
    assert sb.src_rows[key].isVisible() and sb.src_rows[key].selected
    win.filter = None
    win._select_sidebar()
    pump()
    assert not sb.src_rows[key].isVisible()                       # gone once something else is looked at
    db = sb.db
    assert db.focusPolicy() & Qt.FocusPolicy.TabFocus
    hits = []
    db.clicked.connect(lambda: hits.append(1))
    db.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.keyClick(db, Qt.Key.Key_Return)                         # opens Settings › moum deck
    assert hits == [1] and win._settings_win is not None and win._settings_win.panel.section == "deck"
    win.close_settings_window()
    db.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.keyClick(db, Qt.Key.Key_Space)
    assert hits == [1, 1]
    win.close_settings_window()
