"""UX review, first part (U-1, U-2, U-3, U-10, U-11, U-12, the queue's name): the Song and Library menus,
the Rating submenu, Show the song playing (Ctrl L, the play bar's title), the song menu's groups, the tools out
of Settings, the iTunes keys, the words. Offscreen Qt, synthetic data in tmp."""
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from test_ui_u2 import build, labels, lib, open_song_menu, search, select, track  # noqa: F401


def pump(n=5):
    for _ in range(n):
        QApplication.processEvents()


def test_the_rating_submenu_rates_the_selected_songs_and_shows_their_stars(qtbot, lib):
    win = build(qtbot)
    select(win, "Song 2")
    win._sync_actions()
    A = win.actions_by_name
    assert A["rate_0"].isChecked() and not A["rate_4"].isChecked()          # no stars yet
    A["rate_4"].trigger()
    assert track(win, "Song 2").rating == 4
    win._sync_actions()
    assert A["rate_4"].isChecked() and not A["rate_0"].isChecked()
    win.songs_pane.selectAll()
    win._sync_actions()
    assert not any(A[f"rate_{n}"].isChecked() for n in range(6))           # songs with different stars
    assert win._rating_menu in [a.menu() for a in win.menubar.menus["Song"].actions() if a.menu()]


def test_show_the_song_playing_from_another_page_and_from_the_play_bar(qtbot, lib):
    win = build(qtbot)
    A = win.actions_by_name
    win._sync_actions()
    assert not A["show_playing"].isEnabled()                                # nothing playing
    win._release_actions()
    v = win.songs_pane
    row = v.tmodel.row_of(track(win, "Song 6").id)
    win._play_from(v.tmodel.tracks, row)
    win.set_view("albums")
    search(win, "Song 1")
    A["show_playing"].trigger()
    assert win.view == "songs" and win.filter is None and win.search.text() == ""
    assert v.selected_tracks() == [track(win, "Song 6")]
    assert A["show_playing"].shortcut().toString() == "Ctrl+L"
    # a click on the cover / title of the play bar does the same
    win.set_view("artists")
    left = win.transport.left
    assert left.cursor().shape() == Qt.CursorShape.PointingHandCursor
    pos = QPointF(left.width() / 2, left.height() / 2)
    for t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        QApplication.sendEvent(left, QMouseEvent(t, pos, left.mapToGlobal(pos), Qt.MouseButton.LeftButton,
                                                 Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert win.view == "songs" and v.selected_tracks() == [track(win, "Song 6")]


def test_the_song_menu_can_take_songs_out_of_the_library(qtbot, lib):
    win = build(qtbot)
    m = open_song_menu(win, "Song 3")
    act = {a.text().split("\t")[0]: a for a in m.actions()}
    assert act["Remove from library"].text().endswith("\tDel")
    assert "Look up album info online…" not in labels(m)                  # it is on the album's menu (U-26)
    act["Remove from library"].trigger()
    assert all(t.title != "Song 3" for t in win.songs_pane.tmodel.tracks)


def test_the_library_menu_runs_the_tools(qtbot, lib, monkeypatch):
    win = build(qtbot)
    hits = []
    for name in ("open_fix_garbled", "rescan_library", "open_merge_artists", "open_organise"):
        monkeypatch.setattr(win, name, lambda *a, n=name, **k: hits.append(n))
    lib_menu = win.menubar.menus["Library"]
    by = {a.text().split("\t")[0]: a for a in lib_menu.actions() if not a.isSeparator()}
    for label in ("Fix garbled tags…", "Check the files again", "Merge artist names…", "Organise files…"):
        by[label].trigger()
    assert hits == ["open_fix_garbled", "rescan_library", "open_merge_artists", "open_organise"]
    edit = [a.text().split("\t")[0] for a in win.menubar.menus["Edit"].actions() if not a.isSeparator()]
    assert not set(edit) & set(by)                                           # nothing twice


def test_settings_keep_on_off_and_point_to_the_library_menu(qtbot, lib):
    win = build(qtbot)
    win.open_settings("tags")
    pump()
    c = win.settings_panel().controls
    for gone in ("Find garbled", "Merge artist names", "Organise files", "Find duplicates", "Find missing files",
                 "Complete missing tags", "Write tags to files"):
        assert gone not in c
    assert "Check now" in c and "Write changes into the music files" in c
    win.open_settings("online")
    pump()
    c = win.settings_panel().controls
    assert "Look up album info" not in c and "Find missing covers" not in c
    assert "Look up covers and tags online" in c
    win.close_settings_window()


def test_japanese_names(qtbot, lib):
    win = build(qtbot)
    win.set_language("ja")
    assert [t.text() for t in win.menubar.titles] == ["ファイル", "編集", "曲", "表示", "ライブラリ", "コントロール",
                                                      "ヘルプ"]
    A = win.actions_by_name
    assert A["remove"].text().split("\t")[0] == "ライブラリから外す"
    assert A["refresh"].text().split("\t")[0] == "一覧を読み直す"
    assert A["rescan"].text().split("\t")[0] == "ファイルを確かめ直す"
    assert A["show_playing"].text().split("\t")[0] == "再生中の曲を表示"
    assert win.queue_panel.heading.lines()[0] == "キュー"
    assert win.handle_queue.accessibleName() == "キューの幅"
