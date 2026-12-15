"""Sidebar icons, purchase-source icons (schema 8, copied image files, defaults), the collapsible icon-only rail
(toggle, persistence, snap by dragging, tooltips, navigation) and the Japanese strings of all of it.
Offscreen Qt, synthetic images / data in tmp only."""
import json
import sqlite3

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from moum_player import paths
from moum_player.library import purchase_sources as psrc
from moum_player.library import source_icons
from moum_player.library.player_db import _MIGRATIONS, PlayerDB, PlayerDBError
from moum_player.settings import Settings
from moum_player.ui import i18n, icons
from moum_player.ui.panel_handle import SIDEBAR_RAIL, SIDEBAR_SNAP
from moum_player.ui.shell import NavRow
from moum_player.ui.theme import px
from test_japanese_ui import latin_words, shown_texts
from test_panel_resize import drag, saved
from test_ui_u1 import build, lib  # noqa: F401  (lib is a fixture)
from moum_player.library.player_db import SCHEMA_VERSION as P_VERSION  # the newest (11 since U-9)


@pytest.fixture(autouse=True)
def _reset_registry():
    yield
    psrc.set_sources([])
    psrc.set_icon_dir(None)


def make_image(path, color="#c0392b", size=(64, 40)):
    """A plain generic test picture (a coloured block with a lighter circle) - no brand mark."""
    img = QImage(size[0], size[1], QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    p = QPainter(img)
    p.setBrush(QColor("#f5e6c8"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(size[0] // 4, size[1] // 4, size[0] // 2, size[1] // 2)
    p.end()
    assert img.save(str(path))
    return path


def make_svg(path):
    path.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 20"><rect width="40" height="20" '
                    'fill="#2a6fb0"/><circle cx="20" cy="10" r="6" fill="#fff"/></svg>', encoding="utf-8")
    return path


# ---- schema 8 -----------------------------------------------------------------------------------------------
def _v7_file():
    f = paths.app_data_dir() / "player.db"
    f.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(f)
    for v in range(1, 8):
        for stmt in _MIGRATIONS[v].split(";"):
            if stmt.strip():
                c.execute(stmt)
    c.execute("PRAGMA user_version=7")
    c.execute("INSERT INTO sources (key, name, position, builtin, hidden) VALUES ('u_juno', 'Juno', 5, 0, 1)")
    c.execute("INSERT INTO tracks (path_key, path, source, title, updated_at, price) VALUES "
              "('k0', 'C:/k0.flac', 'bandcamp', 'T0', '2024-01-01T00:00:00', 9.5)")
    c.execute("INSERT INTO tracks (path_key, path, source, title, updated_at) VALUES "
              "('k1', 'C:/k1.flac', 'u_juno', 'T1', '2024-01-01T00:00:00')")
    c.commit()
    c.close()
    return f


def test_migration_to_v8_keeps_everything_and_adds_the_icon_column():
    _v7_file()
    db = PlayerDB()
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == P_VERSION and db.writable
    cols = [r[1] for r in db.conn.execute("PRAGMA table_info(sources)")]
    assert cols == ["key", "name", "position", "builtin", "hidden", "icon"]
    got = [(s.key, s.name, s.position, s.builtin, s.hidden, s.icon) for s in db.list_sources()]
    assert got == [("bandcamp", "Bandcamp", 0, True, False, ""), ("beatport", "Beatport", 1, True, False, ""),
                   ("itunes", "iTunes Store", 2, True, False, ""), ("cd", "CD", 3, True, False, ""),
                   ("other", "Other", 4, True, False, ""), ("u_juno", "Juno", 5, False, True, "")]
    ov = db.load_overrides()
    assert (ov["k0"].source, ov["k0"].price) == ("bandcamp", 9.5) and ov["k1"].source == "u_juno"
    db.close()


def test_migration_to_v8_is_safe_when_the_column_is_already_there():
    f = _v7_file()
    c = sqlite3.connect(f)
    c.execute("ALTER TABLE sources ADD COLUMN icon TEXT")          # e.g. a half-finished earlier run
    c.commit()
    c.close()
    db = PlayerDB()
    assert db.recovered_from is None and db.conn.execute("PRAGMA user_version").fetchone()[0] == P_VERSION
    assert len(db.list_sources()) == 6
    db.close()


def test_a_fresh_db_has_the_column_and_an_unusable_value_is_ignored():
    db = PlayerDB()
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == P_VERSION
    db.conn.execute("UPDATE sources SET icon='../../evil.png' WHERE key='cd'")      # a damaged / hand-edited value
    assert [s.icon for s in db.list_sources() if s.key == "cd"] == [""]
    kind, what = psrc.source_icon("cd")
    assert (kind, what) == ("builtin", "disc")
    db.close()


# ---- defaults -----------------------------------------------------------------------------------------------
def test_default_icons_of_the_built_ins_and_custom_sources():
    db = PlayerDB()
    assert {s.key: psrc.source_icon(s.key) for s in db.list_sources()} == {
        "bandcamp": ("builtin", "store"), "beatport": ("builtin", "store"), "itunes": ("builtin", "store"),
        "cd": ("builtin", "disc"), "other": ("builtin", "other")}
    k = db.add_source("Juno")
    assert psrc.source_icon(k) == ("builtin", "store")
    assert psrc.source_icon("no_such_key") == ("builtin", "store") and psrc.source_icon(None) == ("builtin", "store")
    assert set(psrc.DEFAULT_ICONS.values()) <= set(psrc.ICON_KEYS) and psrc.DEFAULT_CUSTOM_ICON in psrc.ICON_KEYS
    for name in psrc.ICON_KEYS:
        assert "src_" + name in icons.SHAPES
    db.close()


# ---- set / replace / remove (with the copied files) ----------------------------------------------------------
def _files(db):
    return sorted(p.name for p in db.icon_dir.glob("*")) if db.icon_dir.exists() else []


def test_set_replace_and_remove_a_source_icon_cleans_up_files(tmp_path):
    db = PlayerDB()
    key = db.add_source("Juno")
    a = make_image(tmp_path / "a.png")
    b = make_image(tmp_path / "b.png", "#2a6fb0")
    v1 = db.set_source_icon_image(key, a)
    assert v1.startswith("file:") and (db.icon_dir / v1[5:]).is_file() and _files(db) == [v1[5:]]
    assert db.icon_dir == paths.app_data_dir() / "source_icons"
    kind, what = psrc.source_icon(key)
    assert kind == "file" and what == db.icon_dir / v1[5:]
    a.unlink()                                                      # the original is not needed any more
    assert psrc.source_icon(key)[0] == "file"
    v2 = db.set_source_icon_image(key, b)                           # replace: the old copy goes
    assert v2 != v1 and _files(db) == [v2[5:]]
    db.set_source_icon(key, "vinyl")                                # a built-in icon replaces the image: copy goes
    assert psrc.source_icon(key) == ("builtin", "vinyl") and _files(db) == []
    v3 = db.set_source_icon_image(key, b)
    db.set_source_icon(key, None)                                   # remove = back to the default
    assert psrc.get(key).icon == "" and psrc.source_icon(key) == ("builtin", "store") and _files(db) == []
    db.close()


def test_the_same_image_on_two_sources_is_kept_until_both_let_go(tmp_path):
    db = PlayerDB()
    k1, k2 = db.add_source("One"), db.add_source("Two")
    img = make_image(tmp_path / "x.png")
    v = db.set_source_icon_image(k1, img)
    assert db.set_source_icon_image(k2, img) == v and len(_files(db)) == 1
    db.set_source_icon(k1, "gift")
    assert _files(db) == [v[5:]]                                    # k2 still uses it
    db.set_source_icon(k2, None)
    assert _files(db) == []
    db.close()


def test_deleting_a_source_removes_its_image(tmp_path):
    db = PlayerDB()
    k = db.add_source("Juno")
    keep = db.add_source("Keep")
    db.set_source_icon_image(k, make_image(tmp_path / "a.png"))
    db.set_source_icon_image(keep, make_image(tmp_path / "b.png", "#1e8449"))
    assert len(_files(db)) == 2
    db.delete_source(k, None)
    assert len(_files(db)) == 1 and psrc.source_icon(keep)[0] == "file"
    db.close()


def test_accepted_and_refused_images(tmp_path):
    db = PlayerDB()
    k = db.add_source("Juno")
    for name, maker in (("p.png", make_image), ("q.jpg", make_image), ("r.jpeg", make_image), ("s.svg", make_svg),
                        ("t.ico", make_image)):
        v = db.set_source_icon_image(k, maker(tmp_path / name))
        assert v.startswith("file:") and v.rsplit(".", 1)[1] in ("png", "jpg", "svg", "ico")
        assert psrc.FILE_NAME_RE.fullmatch(v[5:])
    # refused: wrong type, over the limit, not really an image, a missing file, an unknown source
    (tmp_path / "x.gif").write_bytes(b"GIF89a")
    with pytest.raises(PlayerDBError) as e:
        db.set_source_icon_image(k, tmp_path / "x.gif")
    assert e.value.code == "icon_type"
    big = tmp_path / "big.png"
    big.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * source_icons.MAX_BYTES)
    with pytest.raises(PlayerDBError) as e:
        db.set_source_icon_image(k, big)
    assert e.value.code == "icon_big" and e.value.kw["n"] == 2
    (tmp_path / "fake.png").write_text("not a picture", encoding="utf-8")
    with pytest.raises(PlayerDBError) as e:
        db.set_source_icon_image(k, tmp_path / "fake.png")
    assert e.value.code == "icon_bad"
    (tmp_path / "bad.svg").write_text("<html/>", encoding="utf-8")
    with pytest.raises(PlayerDBError) as e:
        db.set_source_icon_image(k, tmp_path / "bad.svg")
    assert e.value.code == "icon_bad"
    with pytest.raises(PlayerDBError) as e:
        db.set_source_icon_image(k, tmp_path / "nothing.png")
    assert e.value.code == "icon_bad"
    with pytest.raises(PlayerDBError) as e:
        db.set_source_icon_image("nope", make_image(tmp_path / "ok.png"))
    assert e.value.code == "unknown"
    before = _files(db)
    with pytest.raises(PlayerDBError):
        db.set_source_icon(k, "not-an-icon")
    with pytest.raises(PlayerDBError):
        db.set_source_icon(k, "file:0123456789abcdef.png")          # not stored
    assert _files(db) == before and psrc.source_icon(k)[0] == "file"
    # the failed attempts left no stray copy and the source keeps its icon
    db.close()


def test_a_missing_image_file_falls_back_to_the_default(tmp_path):
    db = PlayerDB()
    k = db.add_source("Juno")
    v = db.set_source_icon_image(k, make_image(tmp_path / "a.png"))
    (db.icon_dir / v[5:]).unlink()
    assert psrc.source_icon(k) == ("builtin", "store")
    assert psrc.icon_file("file:../x.png") is None and not psrc.valid_icon_value("file:../x.png")
    db.close()


def test_user_image_is_scaled_to_a_rounded_square_and_crisp_on_hidpi(qapp, tmp_path):
    db = PlayerDB()
    k = db.add_source("Juno")
    db.set_source_icon_image(k, make_image(tmp_path / "wide.png", size=(120, 60)))
    pm = icons.source_pixmap(k, "#000000", 18, 2.0)
    assert (pm.width(), pm.height()) == (36, 36) and pm.devicePixelRatio() == 2.0
    img = pm.toImage()
    assert img.pixelColor(0, 0).alpha() == 0                        # the corner is cut (rounded)
    assert img.pixelColor(18, 18).alpha() == 255                    # the middle is picture
    assert icons.source_pixmap(k, "#000000", 18, 2.0) is pm         # cached
    svg_k = db.add_source("Svgs")
    db.set_source_icon_image(svg_k, make_svg(tmp_path / "s.svg"))
    pm2 = icons.source_pixmap(svg_k, "#000000", 18, 3.0)
    assert pm2.width() == 54 and pm2.toImage().pixelColor(27, 27).alpha() == 255
    db.close()


# ---- the sidebar ----------------------------------------------------------------------------------------------
def test_every_sidebar_row_has_an_icon(qtbot, lib):
    win = build(qtbot)
    sb = win.sidebar
    rows = [*sb.nav.values(), *sb.playlist_rows.values(), *sb.src_rows.values()]
    assert len(sb.nav) == 4 and sb.playlist_rows and sb.src_rows
    assert all(isinstance(r, NavRow) and r.icon is not None for r in rows)
    assert [r.icon for r in sb.nav.values()] == [("glyph", n) for n in
                                                 ("nav_songs", "nav_albums", "nav_artists", "nav_playlists")]
    assert all(r.icon == ("glyph", "nav_deck_playlist") for r in sb.playlist_rows.values())
    assert all(r.icon == ("source", k) for k, r in sb.src_rows.items())
    assert all(r.icon[1] in icons.SHAPES for r in sb.nav.values())
    # the icon is drawn (not just stored): the row's left part has ink pixels, the counts stay on the right
    img = sb.nav["songs"].grab().toImage()
    assert any(img.pixelColor(x, y) != img.pixelColor(img.width() - 1, 0)
               for x in range(px(10), px(28)) for y in range(img.height() // 2 - 4, img.height() // 2 + 4))
    assert sb.nav["songs"].count


def test_icons_follow_the_theme_and_selected_colour(qtbot, lib):
    win = build(qtbot)
    row = win.sidebar.nav["songs"]
    row.set_selected(True)
    from moum_player.ui import theme

    def ink_pixels(img, ink):
        n = 0
        for x in range(px(10), px(28)):
            for y in range(img.height()):
                c = img.pixelColor(x, y)
                if c.alpha() and abs(c.red() - ink.red()) < 40 and abs(c.green() - ink.green()) < 40:
                    n += 1
        return n

    assert ink_pixels(row.grab().toImage(), QColor(theme.INK)) > 10
    win.toggle_dark()                                               # the shell is rebuilt in the other theme
    QApplication.processEvents()
    row = win.sidebar.nav["songs"]
    row.set_selected(True)
    assert ink_pixels(row.grab().toImage(), QColor(theme.INK)) > 10


def test_source_icon_change_rebuilds_the_sidebar_rows(qtbot, lib, tmp_path):
    win = build(qtbot)
    key = win.add_source("Juno")
    assert win.sidebar.src_rows[key].icon == ("source", key)
    sig = win.sidebar.src_sig
    assert win.set_source_icon(key, "cassette")
    assert win.sidebar.src_sig != sig and psrc.source_icon(key) == ("builtin", "cassette")
    assert win.set_source_icon_image(key, str(make_image(tmp_path / "i.png")))
    assert psrc.source_icon(key)[0] == "file"
    assert not win.set_source_icon_image(key, str(tmp_path / "missing.png"))      # an error toast, no crash
    win.delete_source(key, None)
    assert key not in win.sidebar.src_rows and not list((paths.app_data_dir() / "source_icons").glob("*"))


def test_icon_picker_in_the_sources_manager(qtbot, lib, tmp_path, monkeypatch):
    win = build(qtbot)
    win.open_settings("sources")
    QApplication.processEvents()
    mgr = win.settings_panel().sources_mgr
    row = mgr.rows["cd"]
    assert not mgr.pickers["cd"].isVisible()
    row.icon_btn.click()
    QApplication.processEvents()
    pk = mgr.pickers["cd"]
    assert pk.isVisible() and pk.choices["disc"].selected and not pk.reset_btn.isEnabled()
    pk.choices["vinyl"].click()
    QApplication.processEvents()
    mgr = win.settings_panel().sources_mgr
    pk = mgr.pickers["cd"]
    assert pk.isVisible() and psrc.get("cd").icon == "vinyl" and pk.choices["vinyl"].selected   # stays open
    assert pk.reset_btn.isEnabled()
    img = make_image(tmp_path / "mine.png")
    from moum_player.ui import sources_manager

    monkeypatch.setattr(sources_manager.QFileDialog, "getOpenFileName", lambda *a, **k: (str(img), ""))
    pk.choose_btn.click()
    QApplication.processEvents()
    pk = win.settings_panel().sources_mgr.pickers["cd"]
    assert psrc.source_icon("cd")[0] == "file" and not any(c.selected for c in pk.choices.values())
    pk.reset_btn.click()
    QApplication.processEvents()
    assert psrc.get("cd").icon == "" and psrc.source_icon("cd") == ("builtin", "disc")
    assert not list((paths.app_data_dir() / "source_icons").glob("*"))


# ---- the rail --------------------------------------------------------------------------------------------------
def test_toggle_collapses_to_the_rail_and_back(qtbot, lib):
    win = build(qtbot)
    sb = win.sidebar
    assert not win.sidebar_collapsed() and sb.width() == 232 and not sb.rail
    sb.toggle_btn.click()
    QApplication.processEvents()
    assert win.sidebar_collapsed() and sb.rail and sb.width() == px(SIDEBAR_RAIL) == 64
    assert not sb.lib_header.isVisible() and not sb.pl_header.isVisible() and not sb.src_header.isVisible()
    assert sb.pl_rule.isVisible()                                           # thin lines instead of the headers
    assert sb.src_rule.isVisible() == any(sb._src_counts.values())          # U-5: no line for sources of 0 songs
    assert all(r.width() == px(40) and r.height() == px(40) for r in sb.nav.values())
    assert all(p.width() == px(28) and p.compact for p in sb.pills)
    assert sb.logo_mark.isVisible() and sb.toggle_btn.isVisible()
    assert sb.toggle_btn.toolTip() == "Expand sidebar (Ctrl Alt S)"
    assert win.sidebar_collapsed() and saved(win, "sidebar_collapsed") is True and saved(win, "sidebar_width") == 232
    sb.toggle_btn.click()
    QApplication.processEvents()
    assert not sb.rail and sb.width() == 232 and sb.lib_header.isVisible() and sb.toggle_btn.toolTip().startswith("Collapse")
    assert saved(win, "sidebar_collapsed") is False
    # the page keeps its layout: no overlap, the handle sits right after the sidebar
    assert win.handle_sidebar.geometry().left() == sb.geometry().right() + 1


def test_view_menu_and_shortcut_toggle(qtbot, lib):
    win = build(qtbot)
    a = win.actions_by_name["toggle_sidebar"]
    assert [s.toString() for s in a.shortcuts()] == ["Ctrl+Alt+S", "Ctrl+B"]      # iTunes' key, the old one kept
    assert "toggle_sidebar" in dict(win.MENUS)["View"]
    assert a.text().startswith("Collapse sidebar")
    a.trigger()
    assert win.sidebar_collapsed()
    win._sync_actions()
    assert a.text().startswith("Expand sidebar")
    keys = [s.toString() for k, a2 in win.actions_by_name.items() if k != "toggle_sidebar" for s in a2.shortcuts()]
    assert "Ctrl+B" not in keys and "Ctrl+Alt+S" not in keys                                               # no clash with another shortcut
    a.trigger()
    assert not win.sidebar_collapsed()


def test_collapsed_state_is_saved_and_restored(qtbot, lib):
    win = build(qtbot)
    drag(win.handle_sidebar, 40)                                              # a wider full width: 272
    win.toggle_sidebar()
    assert saved(win, "sidebar_collapsed") is True and saved(win, "sidebar_width") == 272
    win.close()
    win2 = build(qtbot, Settings())
    assert win2.sidebar_collapsed() and win2.sidebar.rail and win2.sidebar.width() == px(SIDEBAR_RAIL)
    assert win2.sidebar.toggle_btn.toolTip().startswith("Expand")
    win2.toggle_sidebar()
    assert win2.sidebar.width() == 272                                        # the full width was remembered


def test_bad_collapsed_setting_is_ignored(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"sidebar_collapsed": "yes"}), encoding="utf-8")
    assert Settings(p).get("sidebar_collapsed") is False


def test_dragging_the_sidebar_narrow_snaps_to_the_rail_and_wide_expands_it(qtbot, lib):
    win = build(qtbot)
    drag(win.handle_sidebar, 30)                                              # 262
    drag(win.handle_sidebar, -(262 - (SIDEBAR_SNAP + 5)))                     # just above the threshold: stays full
    assert not win.sidebar_collapsed() and win.sidebar.width() == 180        # clamped at the narrowest full width
    drag(win.handle_sidebar, -80)                                             # past it: the rail
    assert win.sidebar_collapsed() and win.sidebar.width() == px(SIDEBAR_RAIL)
    assert saved(win, "sidebar_collapsed") is True
    assert saved(win, "sidebar_width") == 180
    full = 180
    drag(win.handle_sidebar, 30)                                              # a little: still the rail
    assert win.sidebar_collapsed() and win.sidebar.width() == px(SIDEBAR_RAIL)
    drag(win.handle_sidebar, 56)                                              # wide enough: expands to its old width
    assert not win.sidebar_collapsed() and win.sidebar.width() == full
    assert saved(win, "sidebar_collapsed") is False and win.sidebar.lib_header.isVisible()


def test_one_drag_can_snap_and_expand_again(qtbot, lib):
    win = build(qtbot)
    handle = win.handle_sidebar
    g0 = handle.mapToGlobal(handle.rect().center())
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=handle.rect().center())

    def move(dx):
        QTest.mouseMove(handle, handle.mapFromGlobal(QPoint(g0.x() + dx, g0.y())))
        QApplication.processEvents()
    move(-120)
    assert win.sidebar_collapsed()
    move(-200)
    assert win.sidebar_collapsed() and win.sidebar.width() == px(SIDEBAR_RAIL)
    move(-20)                                                                 # back right by 180 from the far left
    assert not win.sidebar_collapsed()
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=handle.mapFromGlobal(QPoint(g0.x() - 20, g0.y())))
    assert win.sidebar.width() == 232


def test_a_plain_click_on_the_handle_writes_nothing_and_double_click_expands_the_rail(qtbot, lib):
    win = build(qtbot)
    win.toggle_sidebar()
    before = paths.settings_path().read_text(encoding="utf-8")
    QTest.mouseClick(win.handle_sidebar, Qt.MouseButton.LeftButton, pos=win.handle_sidebar.rect().center())
    assert paths.settings_path().read_text(encoding="utf-8") == before and win.sidebar_collapsed()
    QTest.mouseDClick(win.handle_sidebar, Qt.MouseButton.LeftButton, pos=win.handle_sidebar.rect().center())
    assert not win.sidebar_collapsed() and win.sidebar.width() == 232


def test_rail_rows_have_tooltips_and_navigate(qtbot, lib):
    win = build(qtbot)
    key = win.add_source("Juno")
    win.toggle_sidebar()
    QApplication.processEvents()
    sb = win.sidebar
    for k, row in sb.nav.items():
        assert row.toolTip() == row.text() and row.text()
    assert all(r.toolTip() == r.text() for r in sb.playlist_rows.values())
    assert all(r.toolTip() == r.text() for r in sb.src_rows.values())
    assert sb.src_rows[key].toolTip() == "Juno"
    # clicking works as in the full sidebar
    sb.nav["albums"].click()
    assert win.view == "albums" and win.filter is None and sb.nav["albums"].selected
    pid, row = next(iter(sb.playlist_rows.items()))
    row.click()
    assert win.filter == ("pl", pid) and row.selected and not sb.nav["playlists"].selected
    sb.src_rows[key].click()
    assert win.filter == ("src", key) and sb.src_rows[key].selected
    sb.nav["songs"].click()
    assert win.view == "songs" and win.filter is None
    # back to the full sidebar: the long tooltip of a source returns
    win.toggle_sidebar()
    assert sb.src_rows[key].toolTip().startswith("Songs bought from Juno")


def test_rail_pills_are_dots_with_tooltips(qtbot, lib):
    win = build(qtbot)
    win.toggle_sidebar()
    QApplication.processEvents()
    sb = win.sidebar
    assert len(sb.pills) == 2 and sb.db in sb.pills and win.health_pill in sb.pills
    for pill in sb.pills:
        assert pill.compact and pill.width() == pill.height() == px(28)
        assert pill.toolTip().startswith(pill.label)
        assert pill.geometry().center().x() - sb.layout().contentsMargins().left() <= sb.width()
    assert win.health_pill.toolTip().split("\n")[0] == win.health_pill.label
    assert sb.db.toolTip().split("\n")[0] == sb.db.label
    win.toggle_sidebar()
    assert not sb.db.compact and sb.db.toolTip() == sb.db.tip and sb.db.width() > px(28)


def test_rail_survives_theme_zoom_and_language_changes(qtbot, lib):
    win = build(qtbot)
    win.toggle_sidebar()
    win.toggle_dark()
    QApplication.processEvents()
    assert win.sidebar.rail and win.sidebar.width() == px(SIDEBAR_RAIL)
    win.set_zoom(125)
    QApplication.processEvents()
    assert win.sidebar.width() == px(SIDEBAR_RAIL) == 80
    win.set_language("ja")
    QApplication.processEvents()
    assert win.sidebar.rail and win.sidebar.toggle_btn.toolTip() == "サイドバーを広げる (Ctrl Alt S)"
    assert win.sidebar.nav["songs"].toolTip() == "曲"
    win.set_language("en")


def test_rail_scrolls_when_there_are_many_sources(qtbot, lib):
    win = build(qtbot, size=(1440, 900))
    win.set_setting("sources_show_empty", True)              # the new sources have no songs (U-5 hides those)
    for i in range(30):
        win.add_source(f"Shop {i}")
    win.toggle_sidebar()
    QApplication.processEvents()
    sb = win.sidebar
    bar = sb.scroll.verticalScrollBar()
    assert bar.maximum() > 0                                                  # longer than the window: scrollable
    bar.setValue(bar.maximum())
    assert bar.value() == bar.maximum()
    assert sb.pills[0].isVisible()                                            # the pills stay at the foot


# ---- Japanese --------------------------------------------------------------------------------------------------
def test_new_strings_are_japanese(qtbot, lib, tmp_path):
    win = build(qtbot)
    win.set_language("ja")
    QApplication.processEvents()
    assert i18n.tr("Collapse sidebar") == "サイドバーをたたむ" and i18n.tr("Expand sidebar") == "サイドバーを広げる"
    win._sync_actions()
    assert win.actions_by_name["toggle_sidebar"].text().startswith("サイドバーをたたむ")
    win.toggle_sidebar()
    win._sync_actions()
    assert win.actions_by_name["toggle_sidebar"].text().startswith("サイドバーを広げる")
    win.toggle_sidebar()
    win.open_settings("sources")
    QApplication.processEvents()
    mgr = win.settings_panel().sources_mgr
    mgr.rows["cd"].icon_btn.click()
    QApplication.processEvents()
    pk = mgr.pickers["cd"]
    assert pk.choose_btn.text() == "画像を選択…" and pk.reset_btn.text() == "アイコンを外す"
    assert all(c.toolTip() and not latin_words(c.toolTip()) for c in pk.choices.values()), [
        c.toolTip() for c in pk.choices.values()]
    assert not latin_words(pk.hint.text().replace("PNG", "").replace("JPEG", "").replace("SVG", "").replace("ICO", "")
                           .replace("moum player", "").replace("MB", ""))
    for code in ("icon_type", "icon_big", "icon_bad"):
        assert not latin_words(psrc.error_text(PlayerDBError("x", code, n=2)).replace("PNG", "").replace(
            "JPEG", "").replace("SVG", "").replace("ICO", "").replace("MB", "")), code
    assert not {w for t in shown_texts(mgr) for w in latin_words(t)} - {"ICO", "SVG"}, shown_texts(mgr)
    assert not [m for m in i18n.missing() if "idebar" in m or "icon" in m.lower() or "image" in m.lower()], i18n.missing()
    win.set_language("en")


def test_snapping_from_a_wide_sidebar_keeps_the_wide_width(qtbot, lib):
    win = build(qtbot)
    drag(win.handle_sidebar, 68)                                              # 300
    drag(win.handle_sidebar, -170)                                            # 300 -> 130 in steps: clamps at 180, then snaps
    assert win.sidebar_collapsed() and saved(win, "sidebar_width") == 300
    win.toggle_sidebar()
    assert win.sidebar.width() == 300


def test_no_image_copy_when_player_db_is_memory_only(tmp_path):
    db = PlayerDB()
    db._fallback("test")
    k = db.add_source("Juno")
    with pytest.raises(PlayerDBError):
        db.set_source_icon_image(k, make_image(tmp_path / "a.png"))
    assert _files(db) == []
    db.close()
