"""U-9 (UX review): Edit properties gets the stars, Composer and Comment, and a note that no longer reads as if
nothing went to moum deck. player.db version 11 keeps the composer / comment (the player's value in `tracks`, the
file's tags in `library`); the files get them when "Also write tags to file" is on. Offscreen Qt, tmp copies only."""
import sqlite3

import pytest
from PySide6.QtCore import Qt

import moum_player.library.player_db as P
from moum_player.library import deck_reader, overrides, tag_writer as tw
from moum_player.library.player_db import LibRow, Override, PlayerDB, path_key
from moum_player.library.tags import read_file_tags
from moum_player.ui.edit_dialog import EditPanel, StarField
from moum_player.ui.widgets import NoteField

pytest.importorskip("mutagen")
from test_tag_writer import make_file  # noqa: E402
from test_ui_u2 import build, lib, track  # noqa: E402,F401  (lib is a fixture)

COMMENT = "最初の行\nsecond line"


# ---- player.db ----------------------------------------------------------------------------------------------------
def test_version_11_keeps_the_composer_and_the_comment():
    db = PlayerDB()
    assert P.SCHEMA_VERSION == 11 and db.conn.execute("PRAGMA user_version").fetchone()[0] == 11
    assert {"composer", "comment"} <= db._columns("tracks") and {"composer", "comment"} <= db._columns("library")
    db.save_overrides([Override(path="C:/a.flac", composer="坂本龍一", comment=COMMENT)])
    o = db.load_overrides()[path_key("C:/a.flac")]
    assert (o.composer, o.comment) == ("坂本龍一", COMMENT)
    db.save_overrides([Override(path="C:/a.flac")])             # nothing set: the row goes
    assert path_key("C:/a.flac") not in db.load_overrides()
    db.add_library([LibRow(path="C:/b.flac", title="B", composer="Bach", comment="from the file")])
    [r] = db.library_rows()
    assert (r.composer, r.comment) == ("Bach", "from the file")
    db.close()


def test_a_version_10_file_is_updated_and_keeps_its_rows():
    db = PlayerDB()
    db.save_overrides([Override(path="C:/a.flac", title="Kept")])
    path = db.path
    db.close()
    c = sqlite3.connect(path)          # back to what moum player 1.3.21 left: version 10, no such columns
    c.execute("PRAGMA user_version=10")
    c.commit()
    c.close()
    db = PlayerDB()
    assert db.writable and db.conn.execute("PRAGMA user_version").fetchone()[0] == 11
    assert db.load_overrides()[path_key("C:/a.flac")].title == "Kept"
    assert any(p.name.startswith("player.db.before-v11-") for p in path.parent.iterdir())
    db.close()


def test_an_edit_equal_to_the_file_is_not_an_override():
    from moum_player.library.models import Track

    t = Track(id=1, path="C:/a.flac", composer="Bach", tag_composer="Bach", comment="x", tag_comment="x")
    o = overrides.override_for(t, None, {"composer": "Bach", "comment": " x "})
    assert o.composer is None and o.comment is None and o.is_empty()
    o = overrides.override_for(t, None, {"composer": "", "comment": "new"})
    assert (o.composer, o.comment) == ("", "new")             # '' = emptied on purpose
    overrides.apply_one(t, o)
    assert (t.composer, t.comment) == ("", "new")
    overrides.apply_one(t, None)
    assert (t.composer, t.comment) == ("Bach", "x")


# ---- tags ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("ext", [".mp3", ".m4a", ".flac", ".ogg", ".aiff"])
def test_composer_and_comment_round_trip_in_the_files(tmp_path, ext):
    p = make_file(tmp_path, ext)
    assert tw.write_tags(p, {"title": "T", "composer": "坂本龍一", "comment": COMMENT}) is True
    ft = read_file_tags(p)
    assert (ft.composer, ft.comment) == ("坂本龍一", COMMENT), ext
    got = tw.read_values(p)
    assert (got["composer"], got["comment"]) == ("坂本龍一", COMMENT)
    assert tw.write_tags(p, {"composer": "", "comment": ""}) is True          # emptied: the tags go
    ft = read_file_tags(p)
    assert (ft.composer, ft.comment, ft.title) == ("", "", "T")


def test_itunes_own_mp3_comments_are_not_the_comment_and_stay(tmp_path):
    from mutagen.id3 import COMM, ID3

    p = make_file(tmp_path, ".mp3")
    t = ID3()
    t.add(COMM(encoding=1, lang="eng", desc="iTunNORM", text=[" 00000A1B 00000B2C"]))
    t.save(str(p), v2_version=3)
    assert read_file_tags(p).comment == ""
    tw.write_tags(p, {"comment": "mine"})
    t = ID3(str(p))
    assert sorted(str(f.desc) for f in t.getall("COMM")) == ["", "iTunNORM"]
    assert read_file_tags(p).comment == "mine"


def test_deck_comment_is_read_without_moum_players_own_note(tmp_path):
    from synth import make_deck_db

    db = tmp_path / "deck.db"
    make_deck_db(db, [{"rel_path": "C:/m/a.flac", "title": "A"}, {"rel_path": "C:/m/b.flac", "title": "B"}], [])
    c = sqlite3.connect(db)
    cols = {r[1] for r in c.execute("PRAGMA table_info(tracks)")}
    if "comment" not in cols:
        c.execute("ALTER TABLE tracks ADD COLUMN comment TEXT")
    c.execute("UPDATE tracks SET comment='Live take [moum player] bandcamp · 2024-03-05' WHERE title='A'")
    c.execute("UPDATE tracks SET comment='[moum player] cd' WHERE title='B'")
    c.commit()
    c.close()
    data = deck_reader.read_library(db)
    got = {t.title: (t.comment, t.tag_comment, t.composer) for t in data.tracks}
    assert got == {"A": ("Live take", "Live take", ""), "B": ("", "", "")}


# ---- the dialog ---------------------------------------------------------------------------------------------------
def test_the_dialog_has_stars_composer_and_comment(qtbot):
    p = EditPanel("track", "Song", {"title": "Song", "composer": "Bach", "comment": COMMENT, "rating": 3}, "C:/a.flac")
    qtbot.addWidget(p)
    assert isinstance(p.stars, StarField) and p.stars.stars == 3 and p.rating_change() is None
    assert list(p.fields)[8:11] == ["year", "composer", "comment"]
    assert isinstance(p.fields["comment"], NoteField) and p.fields["comment"].text() == COMMENT
    assert "moum deck's tags are not changed" in p.note.text()
    p.stars.pick(3)                                          # the star it has: no stars
    assert p.rating_change() == 0
    p.stars.pick(5)
    assert p.rating_change() == 5
    p.stars.set_stars(3)                                     # back as it was: no change
    assert p.rating_change() is None
    vals = p.values()
    assert vals["composer"] == "Bach" and vals["comment"] == COMMENT and "rating" not in vals


def test_keys_on_the_stars_and_in_the_comment(qtbot):
    p = EditPanel("track", "Song", {"title": "Song", "rating": 2}, "C:/a.flac")
    qtbot.addWidget(p)
    p.show()
    qtbot.keyClick(p.stars, Qt.Key.Key_Right)
    assert p.stars.stars == 3
    qtbot.keyClick(p.stars, Qt.Key.Key_5)
    assert p.stars.stars == 5
    qtbot.keyClick(p.stars, Qt.Key.Key_Delete)
    assert p.stars.stars == 0 and p.stars.accessibleDescription() == "No stars"
    assert p.stars.focusPolicy() == Qt.FocusPolicy.StrongFocus
    saved = []
    p.save_requested.connect(lambda v, w: saved.append(v))
    c = p.fields["comment"]
    c.setFocus()
    qtbot.keyClicks(c, "one")
    qtbot.keyClick(c, Qt.Key.Key_Return)                     # a new line, not "Save"
    qtbot.keyClicks(c, "two")
    assert saved == [] and c.text() == "one\ntwo"
    qtbot.keyClick(c, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert saved and saved[0]["comment"] == "one\ntwo"


def test_several_songs_whose_stars_differ_are_left_alone(qtbot):
    p = EditPanel("multi", "2 songs", {"artist": "A", "rating": None}, "2 files", mixed={"rating", "comment"})
    qtbot.addWidget(p)
    assert p.stars.stars is None and p.rating_change() is None
    assert p.fields["comment"].placeholderText() == "Mixed"
    p.stars.pick(4)
    assert p.rating_change() == 4


def test_album_has_no_stars(qtbot):
    p = EditPanel("album", "Album", {"album": "Album"}, "3 files")
    qtbot.addWidget(p)
    assert p.stars is None and "composer" not in p.fields


# ---- in the window ------------------------------------------------------------------------------------------------
def test_edit_properties_saves_stars_composer_and_comment(qtbot, lib, deck_db_path):
    win = build(qtbot)
    t = track(win, "Song 1")
    win.edit_track(t)
    p = win.overlay.panel
    p.tags.setChecked(False)
    p.fields["composer"].setText("坂本龍一")
    p.fields["comment"].setText(COMMENT)
    p.stars.pick(4)
    p.save_btn.click()
    win.wait_jobs()
    assert win.overlay is None
    assert (t.composer, t.comment, t.rating) == ("坂本龍一", COMMENT, 4)
    row = PlayerDB().load_overrides()[path_key(t.path)]
    assert (row.composer, row.comment) == ("坂本龍一", COMMENT)
    # the stars went the same way as from the song menu: player.db, then moum deck (closed here), which now has them
    st = PlayerDB().song_stats().get(path_key(t.path))
    deck = sqlite3.connect(deck_db_path).execute("SELECT rating FROM tracks WHERE title='Song 1'").fetchone()[0]
    assert (st is not None and st.rating == 4) or deck == 4
    win.edit_track(t)                                        # shown again as saved
    p = win.overlay.panel
    assert p.fields["composer"].text() == "坂本龍一" and p.stars.stars == 4
    win.close_overlay()
    win.close()


def test_writing_the_tags_puts_composer_and_comment_in_the_file(qtbot, lib):
    win = build(qtbot)
    t = track(win, "Song 2")
    win.edit_track(t)
    p = win.overlay.panel
    assert p.tags.isChecked()
    p.fields["composer"].setText("Bach")
    p.fields["comment"].setText("note")
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    ft = read_file_tags(t.path)
    assert (ft.composer, ft.comment) == ("Bach", "note")
    win.close()


# ---- review of fix/ux-props: deleting a source keeps a row that holds a composer / comment; Undo tag writes ----------
def test_deleting_a_source_keeps_a_row_that_holds_a_comment():
    db = PlayerDB()
    key = db.add_source("My shop") if hasattr(db, "add_source") else None
    assert key
    db.save_overrides([Override(path="C:/a.flac", source=key, comment="note", composer="Bach"),
                       Override(path="C:/b.flac", source=key)])
    db.delete_source(key)
    ov = db.load_overrides()
    assert (ov[path_key("C:/a.flac")].comment, ov[path_key("C:/a.flac")].composer) == ("note", "Bach")
    assert path_key("C:/b.flac") not in ov                       # a row that held only the source still goes
    db.close()


def test_undo_tag_writes_puts_back_the_composer_and_the_comment():
    from moum_player.library import tag_undo
    from moum_player.library.models import Track

    t = Track(id=1, path="C:/a.flac", composer="New C", comment="New note")
    row = LibRow(path="C:/a.flac", composer="New C", comment="New note")
    ov = Override(path="C:/a.flac", composer="New C", comment="New note")
    entry = {"path": "C:/a.flac", "old": {"composer": "Old C", "comment": "Old note"},
             "new": {"composer": "New C", "comment": "New note"}}
    plan = tag_undo.plan_one(entry, t, ov, row)
    assert plan.lib_values == {"composer": "Old C", "comment": "Old note"}
    assert {"composer", "comment"} <= set(plan.reverted)
    db = PlayerDB()
    db.add_library([row])
    db.set_library_values({path_key("C:/a.flac"): plan.lib_values})
    [r] = db.library_rows()
    assert (r.composer, r.comment) == ("Old C", "Old note")
    db.close()
