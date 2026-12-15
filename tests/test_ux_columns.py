"""U-8 (UX review): the song list can show Genre, Year, Album artist, Composer, Comment and File format (all off
until picked in Columns), sort by them (unset last), and the search finds a genre, a composer and a year."""
from moum_player.ui import song_list as SL
from test_ui_u2 import build, lib, track  # noqa: F401

NEW = ("genre", "year", "albumartist", "composer", "comment", "format")


def test_the_new_columns_are_optional_and_off_by_default(qtbot, lib):
    win = build(qtbot)
    assert set(NEW) <= set(SL.OPTIONAL)
    keys = [c[0] for c in SL.visible_columns(win.effective_cols())]
    assert not set(NEW) & set(keys)
    for k in NEW:
        win.set_column(k, True)
    keys = [c[0] for c in SL.visible_columns(win.effective_cols())]
    assert set(NEW) <= set(keys) and keys.index("genre") > keys.index("album") and keys.index("time") > keys.index("format")
    assert win.settings.get("columns")["genre"] is True            # remembered
    win.close()


def test_sorting_by_the_new_columns_puts_unset_values_last(qtbot, lib):
    win = build(qtbot)
    t = track(win, "Song 0")
    c = win.cache
    t.composer, t.comment = "Bach", "x"
    c.stats_changed([t])                                            # rebuilds the song's sort keys
    for key, attr in (("composer", "composer"), ("comment", "comment"), ("genre", "genre"), ("format", "file_format"),
                      ("albumartist", "album_artist")):
        got = c.sort(list(c.tracks), key)
        vals = [getattr(x, attr) for x in got]
        assert vals == sorted(vals, key=lambda v: (v == "", str(v).casefold())), key     # empty ones last
    assert c.sort(list(c.tracks), "composer")[0] is t
    win.close()


def test_the_search_finds_a_genre_a_composer_and_a_year(qtbot, lib):
    win = build(qtbot)
    c = win.cache
    t = track(win, "Song 3")
    t.composer = "坂本龍一"
    c.stats_changed([t])
    assert {x.display_title for x in c.search("house")} >= {"Song 0", "Song 3"}      # genre
    assert [x.display_title for x in c.search("坂本")] == ["Song 3"]                   # composer
    assert {x.display_title for x in c.search("2020")} >= {"Song 0"}                   # year
    win.close()


def test_the_columns_menu_lists_them_and_japanese_headers_exist(qtbot, lib):
    from moum_player.ui import i18n_ja

    win = build(qtbot)
    win._columns_menu()
    texts = [a.text() for a in win._open_popup.actions()]
    for name in ("Genre", "Year", "Album artist", "Composer", "Comment", "File format"):
        assert name in texts, name
    win._open_popup.close()
    for c in SL.COLUMNS:
        if c[0] in NEW:
            assert c[1] in i18n_ja.JA, c[1]
    win.close()
