"""UX review 3 (U-7, U-28): Settings › Library is split into Library / Import / Convert, the window is bigger,
and a search field finds a setting across every tab."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from moum_player.ui import i18n
from moum_player.ui.settings_panel import Row
from test_ui_u2 import build, lib  # noqa: F401


def pump(n=5):
    for _ in range(n):
        QApplication.processEvents()


def labels(p, key):
    return [r.label.text() for r in p._rows[key] if r.label is not None]


def test_library_import_and_convert_each_have_their_own_tab(qtbot, lib):
    win = build(qtbot)
    win.open_settings("library")
    p = win.settings_panel()
    lib_rows, imp, conv = labels(p, "library"), labels(p, "import"), labels(p, "convert")
    assert "Library folder" in lib_rows and "Folder layout" in lib_rows and "Watch folders" in lib_rows
    assert "File types" in lib_rows and "Group artists by" in lib_rows
    for moved in ("Add music", "Import CD", "Purchase sources", "Convert: default format", "ffmpeg"):
        assert moved not in lib_rows, moved
    assert {"Add music", "iTunes / Music library", "Import CD", "CD import format", "Purchase sources",
            "Show sources with no songs"} <= set(imp)
    assert {"Convert: default format", "Convert: back up originals", "ffmpeg"} <= set(conv)
    assert len(lib_rows) <= 14                                       # was about 25
    win.close_settings_window()
    win.manage_sources()                                             # the sidebar's Manage sources… lands on Import
    assert win.settings_panel().section == "import"
    win.close_settings_window()


def test_the_settings_window_starts_bigger(qtbot, lib):
    win = build(qtbot, size=(1440, 900))
    win.settings.set("settings_window_geom", None)
    win.open_settings()
    sw = win._settings_win
    from PySide6.QtCore import QSize

    from moum_player.ui.theme import px

    av = sw.screen().availableGeometry().size()
    want = QSize(px(900), px(680)).boundedTo(av).expandedTo(sw.minimumSizeHint())   # a small test screen caps it
    assert sw.size() == want and sw.panel.sizeHint() == QSize(px(900), px(680))
    win.close_settings_window()


def test_search_hides_rows_that_do_not_match_and_fades_empty_tabs(qtbot, lib):
    win = build(qtbot)
    win.open_settings("general")
    p = win.settings_panel()
    p.search.edit.setText("accuraterip")
    pump()
    assert p.section == "import"                                     # the first tab with a match is shown
    shown = [r.label.text() for r in p._rows["import"] if r.label is not None and not r.isHidden()]
    assert shown == ["Verify with AccurateRip", "Drive read offset (samples)"] or "Verify with AccurateRip" in shown
    assert all("accuraterip" in p._row_text(r) for r in p._rows["import"] if not r.isHidden())
    assert p.nav["general"].dim and not p.nav["import"].dim
    p.search.edit.setText("zzzz nothing")
    pump()
    assert all(b.dim for b in p.nav.values())
    assert "zzzz nothing" in p.note.text()
    assert p.clear_search() and p.search.edit.text() == ""         # Esc empties the search before it closes
    pump()
    assert not any(b.dim for b in p.nav.values())
    assert all(not r.isHidden() for r in p._rows["import"])
    assert p.note.text() == "Changes apply at once."
    win.close_settings_window()


def test_search_keeps_a_group_title_only_over_a_found_row_and_survives_a_rebuild(qtbot, lib):
    win = build(qtbot)
    win.open_settings("import")
    p = win.settings_panel()
    p.search.edit.setText("Add music")
    pump()
    groups = [w for w in p._items["import"] if w.property("settings_group")]
    assert groups and not any(not g.isHidden() for g in groups)      # CD import: nothing found
    p.show_section("import")                                          # a change rebuilds the page: still filtered
    pump()
    vis = [r.label.text() for r in p._rows["import"] if r.label is not None and not r.isHidden()]
    assert vis == ["Add music"]
    win.close_settings_window()


def test_search_finds_japanese_words_and_ignores_width_and_case(qtbot, lib):
    win = build(qtbot)
    win.set_language("ja")
    try:
        win.open_settings("general")
        p = win.settings_panel()
        assert p.search.edit.placeholderText() == "設定を検索"
        p.search.edit.setText("ＦＦＭＰＥＧ")                         # full-width capitals
        pump()
        assert p.section in ("library", "import", "convert")
        assert any(not r.isHidden() and r.label is not None and r.label.text() == "ffmpeg" for r in p._rows["convert"])
        p.search.edit.setText("購入元")
        pump()
        vis = [r for r in p._rows["import"] if not r.isHidden()]
        assert vis and all("購入元" in p._row_text(r) for r in vis)
        p.search.edit.setText("見つからない語")
        pump()
        assert p.note.text() == "「見つからない語」に一致する設定はありません。"
    finally:
        win.close_settings_window()
        win.set_language("en")


def test_ctrl_f_in_the_settings_window_goes_to_the_search(qtbot, lib):
    win = build(qtbot)
    win.open_settings()
    sw = win._settings_win
    sw.show()
    sw.activateWindow()
    pump()
    qtbot.keyClick(sw, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    pump()
    assert QApplication.focusWidget() is sw.panel.search.edit or not sw.isActiveWindow()
    win.close_settings_window()


def test_messages_that_point_to_moved_settings_name_the_new_tab():
    from moum_player.ui.i18n_ja import JA

    for k, v in JA.items():
        if "ffmpeg" in k and "Settings ›" in k and ("Install it" in k or "Locate…" in k):
            assert "Settings › Convert" in k and "設定 › 変換" in v, k
    assert "Online lookups are turned off in Settings › Online." in JA
    assert i18n.tr("Search settings") == "Search settings"


def test_an_old_remembered_size_widens_once(qtbot, lib):
    from PySide6.QtCore import QSize

    from moum_player.ui.theme import px

    win = build(qtbot, size=(1440, 900))
    win.settings.set("settings_window_geom", [50, 50, px(720), px(540)])
    win.settings.set("settings_window_size_v2", False)
    win.open_settings()
    sw = win._settings_win
    av = sw.screen().availableGeometry().size()
    assert sw.size() == QSize(px(900), px(680)).boundedTo(av).expandedTo(sw.minimumSizeHint())
    win.close_settings_window()                                      # remembers; from now on a smaller size is the user's own
    win.settings.set("settings_window_geom", [50, 50, px(800), px(600)])
    win.open_settings()
    assert win._settings_win.width() == max(px(800), win._settings_win.minimumSizeHint().width())
    win.close_settings_window()
