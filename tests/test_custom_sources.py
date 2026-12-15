"""User-defined purchase sources: the schema-7 migration keeps the songs' sources, add / rename / reorder /
hide / delete (with the songs moved in one step), an unknown key shows as Other, the edit dialog's "+ Add…",
the sidebar, search by source name, Japanese labels. Offscreen Qt, tmp data only."""
import sqlite3

import pytest
from PySide6.QtWidgets import QApplication

from moum_player import paths
from moum_player.library import purchase_sources as psrc
from moum_player.library.player_db import _MIGRATIONS, Override, PlayerDB, PlayerDBError, path_key
from moum_player.ui import i18n
from test_japanese_ui import latin_words, shown_texts
from test_p2_ui import build
from test_ui_sources import _lib
from moum_player.library.player_db import SCHEMA_VERSION as P_VERSION  # the newest (11 since U-9)


@pytest.fixture(autouse=True)
def _reset_registry():
    yield
    psrc.set_sources([])


def test_migration_from_v6_keeps_song_sources():
    f = paths.app_data_dir() / "player.db"
    f.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(f)
    for v in range(1, 7):
        for stmt in _MIGRATIONS[v].split(";"):
            if stmt.strip():
                c.execute(stmt)
    c.execute("PRAGMA user_version=6")
    for i, src in enumerate(("bandcamp", "cd", None)):
        c.execute("INSERT INTO tracks (path_key, path, source, title, updated_at, price, label) VALUES (?,?,?,?,?,?,?)",
                  (f"k{i}", f"C:/k{i}.flac", src, f"T{i}", "2024-01-01T00:00:00", 9.5 if i == 0 else None, "L"))
    c.commit()
    c.close()
    db = PlayerDB()
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == P_VERSION
    assert [(s.key, s.builtin, s.hidden) for s in db.list_sources()] == [
        ("bandcamp", True, False), ("beatport", True, False), ("itunes", True, False), ("cd", True, False),
        ("other", True, False)]
    got = {k: (o.source, o.title, o.price, o.label) for k, o in db.load_overrides().items()}
    assert got == {"k0": ("bandcamp", "T0", 9.5, "L"), "k1": ("cd", "T1", None, "L"), "k2": (None, "T2", None, "L")}
    key = db.add_source("Juno")                       # the old CHECK list is gone: a custom key can be stored
    db.save_overrides([Override(path="C:/k1.flac", source=key, title="T1")])
    assert {o.source for o in db.load_overrides().values()} >= {key}
    db.close()


def test_add_rename_reorder_hide_delete():
    db = PlayerDB()
    a = db.add_source("  Juno   Download ")
    assert a.startswith("u_") and psrc.source_label(a) == "Juno Download"
    b = db.add_source("Boomkat")
    assert [s.key for s in db.list_sources()][-2:] == [a, b]
    with pytest.raises(PlayerDBError):
        db.add_source("juno download")                # same name (any case)
    with pytest.raises(PlayerDBError):
        db.add_source("bandcamp")                     # a built-in's name
    with pytest.raises(PlayerDBError):
        db.add_source("   ")
    songs = [Override(path=f"C:/m/{i}.flac", source=a if i < 2 else b, title=f"T{i}") for i in range(3)]
    db.save_overrides(songs)
    db.rename_source(a, "Juno")                       # song rows are not touched
    assert psrc.source_label(a) == "Juno" and {o.source for o in db.load_overrides().values()} == {a, b}
    with pytest.raises(PlayerDBError):
        db.rename_source("bandcamp", "Bc")
    db.move_source(b, -1)
    order = [s.key for s in db.list_sources()]
    assert order[-2:] == [b, a]
    db.move_source(order[0], -1)                      # already first: stays
    assert [s.key for s in db.list_sources()] == order
    db.set_source_hidden("beatport", True)
    assert "beatport" not in [s.key for s in psrc.visible_sources()] and psrc.is_known("beatport")
    db.set_source_hidden("beatport", False)
    # delete: its songs move to another source in the same step
    assert db.source_usage(a) == 2
    assert db.delete_source(a, move_to=b) == 2
    assert not psrc.is_known(a) and {o.source for o in db.load_overrides().values()} == {b}
    with pytest.raises(PlayerDBError):
        db.delete_source("cd")                        # built-in: hide instead
    with pytest.raises(PlayerDBError):
        db.delete_source(b, move_to="nope")           # unknown target: nothing changes
    assert psrc.is_known(b) and db.source_usage(b) == 3
    assert db.delete_source(b, move_to=None) == 3     # no source: the songs keep their other edits
    ov = db.load_overrides()
    assert {o.source for o in ov.values()} == {None} and {o.title for o in ov.values()} == {"T0", "T1", "T2"}
    db.close()


def test_unknown_key_is_other_not_a_crash():
    db = PlayerDB()
    db.save_overrides([Override(path="C:/a.flac", source="cd", title="A")])
    db.conn.execute("UPDATE tracks SET source='from_newer_version'")     # a key this table does not have
    assert db.load_overrides()[path_key("C:/a.flac")].source == "other"
    assert psrc.source_label("from_newer_version") == "Other" and psrc.source_name("zzz") == "Other"
    with pytest.raises(PlayerDBError):
        db.save_overrides([Override(path="C:/b.flac", source="napster")])
    db.close()


def test_hidden_state_and_order_survive_reopen():
    db = PlayerDB()
    k = db.add_source("Qobuz")
    db.set_source_hidden("cd", True)
    db.move_source(k, -1)
    db.close()
    psrc.set_sources([])
    db2 = PlayerDB()
    names = [(s.key, s.hidden) for s in db2.list_sources()]
    assert names.index((k, False)) == 4 and ("cd", True) in names
    db2.close()


def test_edit_dialog_quick_add_and_multi(qtbot, tmp_path, deck_db_path):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    t = win.cache.tracks[0]
    win.edit_track(t)
    p = win.overlay.panel
    assert set(p.chips) == {"bandcamp", "beatport", "itunes", "cd", "other"} and p.add_chip.text() == "+ Add…"
    p.add_chip.click()
    assert p.add_row.isVisibleTo(p)
    p.add_edit.setText("Juno Download")
    p.add_source_now()
    key = p.source()
    assert key and key.startswith("u_") and p.chips[key].text() == "Juno Download" and p.chips[key].isChecked()
    assert not p.add_row.isVisibleTo(p)
    p.add_chip.click()
    p.add_edit.setText("juno download")                 # the same name selects the existing source
    p.add_source_now()
    assert p.source() == key
    win.grab()
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert next(x for x in win.cache.tracks if x.id == t.id).source == key
    assert win.sidebar.src_rows[key].count == "1"
    # several songs at once
    win.edit_multi(win.cache.tracks[1:3])
    p2 = win.overlay.panel
    assert key in p2.chips and p2.source() is None
    p2.add_chip.click()
    p2.add_edit.setText("Boomkat")
    k2 = p2.add_source_now()
    p2.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert [x.source for x in win.cache.tracks[1:3]] == [k2, k2]
    assert win.sidebar.src_rows[k2].count == "2"


def test_sidebar_search_page_and_manager(qtbot, tmp_path, deck_db_path):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    key = win.add_source("Juno Download")
    first = win.cache.tracks[0]
    win.edit_track(first)
    p = win.overlay.panel
    p.chips[key].click()
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    row = win.sidebar.src_rows[key]
    assert row.text() == "Juno Download" and row.count == "1"
    assert list(win.sidebar.src_rows)[-1] == key                     # after the built-ins, in order
    row.click()
    assert win.filter == ("src", key) and len(win.songs_pane.tmodel.tracks) == 1
    win.set_view("songs")
    assert [x.id for x in win.cache.search("juno")] == [first.id]    # search by the source name
    win.rename_source(key, "Juno")
    assert win.sidebar.src_rows[key].text() == "Juno" and len(win.cache.search("juno")) == 1
    assert win.cache.search("download") == []
    # Settings > Import manager
    win.open_settings("import")
    mgr = win.settings_panel().sources_mgr
    assert list(mgr.rows)[-1] == key and mgr.rows[key].rename_btn.isEnabled()
    assert not mgr.rows["cd"].delete_btn.isEnabled() and not mgr.rows["cd"].rename_btn.isEnabled()
    mgr.rows["cd"].hide_btn.click()
    assert "cd" not in win.sidebar.src_rows and "cd" in win.settings_panel().sources_mgr.rows
    mgr = win.settings_panel().sources_mgr
    mgr.add_edit.setText("Boomkat")
    mgr.add_btn.click()
    mgr = win.settings_panel().sources_mgr
    k2 = list(mgr.rows)[-1]
    assert psrc.source_label(k2) == "Boomkat"
    # deleting a source that songs use moves them where asked, at once
    assert win.delete_source(key, move_to=k2)
    assert next(x for x in win.cache.tracks if x.id == first.id).source == k2 and key not in win.sidebar.src_rows
    assert win.sidebar.src_rows[k2].count == "1"
    win.manage_sources()
    assert win.settings_panel().section == "import"
    # the Delete button of a source songs use asks first: nothing changes until an item is picked
    win.settings_panel().sources_mgr.delete_clicked(k2, None)
    assert psrc.is_known(k2)
    win._menu = None


def test_japanese_labels_for_the_new_ui(qtbot, tmp_path, deck_db_path):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    key = win.add_source("Juno Download")
    win.set_language("ja")
    i18n.clear_missing()
    QApplication.processEvents()
    leaks = set()
    win.open_settings("import")
    win.settings_panel().grab()
    for t in shown_texts(win.settings_panel()):
        if latin_words(t):
            leaks.add(("settings", t[:60]))
    win.close_settings_window()
    win.edit_track(win.cache.tracks[0])
    p = win.overlay.panel
    p.add_chip.click()
    win.grab()
    for t in shown_texts(win.overlay):
        if latin_words(t):
            leaks.add(("edit", t[:60]))
    assert p.add_chip.text() == "+ 追加…" and p.chips[key].text() == "Juno Download"     # the user's name stays as typed
    win.close_overlay()
    assert not {x for x in leaks if "Juno" not in x[1]}, leaks
    assert not [m for m in i18n.missing() if "ource" in m or "Add" in m], i18n.missing()
    assert i18n.tr("Manage sources…") == "購入元を管理…"


def test_migration_survives_dangling_artwork_id_and_names_clash_in_both_languages():
    f = paths.app_data_dir() / "player.db"
    f.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(f)
    for v in range(1, 7):
        for stmt in _MIGRATIONS[v].split(";"):
            if stmt.strip():
                c.execute(stmt)
    c.execute("PRAGMA user_version=6")
    c.execute("INSERT INTO tracks (path_key, path, source, artwork_id, updated_at) VALUES ('k','C:/k.flac','cd',99,'2024-01-01T00:00:00')")
    c.commit()
    c.close()
    db = PlayerDB()
    assert db.recovered_from is None and db.load_overrides()["k"].source == "cd" and db.load_overrides()["k"].artwork_id is None
    with pytest.raises(PlayerDBError) as e:
        db.add_source("その他")                        # a built-in's Japanese name is taken too
    assert e.value.code == "duplicate"
    db.close()


def test_error_text_is_japanese_in_ja():
    i18n.set_language("ja")
    try:
        exc = PlayerDBError("x", "duplicate", name="Juno")
        assert psrc.error_text(exc) == "「Juno」という購入元はすでにあります。"
    finally:
        i18n.set_language("en")


def test_sidebar_rebuilds_leave_no_stale_rows(qtbot, tmp_path, deck_db_path):
    from moum_player.ui.shell import NavRow

    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    win.set_setting("sources_show_empty", True)          # new sources have no songs yet; show them anyway

    def visible_labels():
        QApplication.processEvents()                     # shows the new rows; deleteLater() widgets are not flushed by this
        # a replaced row that is still a visible child would be painted under the new one
        return [r.text() for r in win.sidebar.findChildren(NavRow) if r.isVisibleTo(win.sidebar)]

    k = win.add_source("Juno Download")
    win.add_source("Boomkat")
    win.rename_source(k, "Juno")
    win.move_source(k, -1)
    win.set_source_hidden("cd", True)
    win._refresh_sidebar()
    win._refresh_sidebar()
    labels = visible_labels()
    assert len(labels) == len(set(labels)), labels
    assert "Juno" in labels and "CD" not in labels and "Juno Download" not in labels
    for _ in range(3):                                   # the deck playlists section rebuilds on every refresh
        win.set_source_hidden("cd", False)
        win.set_source_hidden("cd", True)
        win.sidebar.set_playlists([(1, "Warm-up", 3), (2, "Peak", 5)])
    win.sidebar.set_playlists_visible(True)
    for _ in range(3):                                   # back to back, no event loop in between: old rows must be hidden at once
        win.sidebar.set_playlists([(1, "Warm-up", 3), (2, "Peak", 5)])
        win.sidebar.set_sources(psrc.visible_sources())
    labels = visible_labels()
    assert len(labels) == len(set(labels)), labels
    assert labels.count("Warm-up") == 1 and labels.count("Peak") == 1
