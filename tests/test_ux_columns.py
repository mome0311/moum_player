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


# ---- U-16 / U-20 / U-21 -------------------------------------------------------------------------------------------
def test_albums_sort_by_artist_and_year_and_a_short_total_reads_0_24(qtbot, lib):
    from moum_player.ui.mainwin.common import total_text
    assert total_text(24) == "0:24" and total_text(0) == "0 min" and total_text(180) == "3 min"
    win = build(qtbot)
    win.set_album_sort("artist")
    names = [(a.artist.casefold(), a.name.casefold()) for a in win.albums()]
    assert names == sorted(names)
    win.set_album_sort("year")
    years = [a.year for a in win.albums()]
    assert years == sorted((y for y in years if y), reverse=True) + [y for y in years if not y]
    win.set_album_sort("year_old")
    years = [a.year for a in win.albums() if a.year]
    assert years == sorted(years)
    assert win.settings.get("album_sort") == "year_old"
    win.close()


def test_an_artist_page_lists_the_songs_album_by_album_with_a_band_above_each(qtbot, lib):
    win = build(qtbot)
    win.open_artist("Alpha")
    tracks = win.songs_pane.tmodel.tracks
    assert win.page.page() == "songs" and len(tracks) == 5
    keys = [t.album for t in tracks]
    assert keys == ["First Album"] * 3 + ["Second"] * 2                     # album by album, not mixed
    heads = win.songs_pane.tmodel.album_heads
    assert sorted(heads) == [0, 3] and heads[0][0] == "First Album" and heads[3][0] == "Second"
    assert heads[0][1] == 2020 and not win.page.songs.header.sortable
    assert win.songs_pane.sizeHintForRow(0) > win.songs_pane.sizeHintForRow(1)       # the band makes row 0 taller
    win.set_view("songs")
    assert not win.songs_pane.tmodel.album_heads
    win.close()


def test_the_genre_pill_lists_genres_and_filters_the_songs(qtbot, lib):
    """M2: a list of the genres (biggest first, one spelling per genre) on the Songs page; picking one shows only its
    songs with a chip that takes the filter off again."""
    win = build(qtbot)
    t0, t1, t2 = track(win, "Song 0"), track(win, "Song 1"), track(win, "Song 5")
    for t, g in ((t0, "House"), (t1, "house "), (t2, "Techno")):
        t.genre = g
    win.cache.stats_changed([t0, t1, t2])
    win.refresh()
    assert win.page.genre_btn.isVisible()
    gs = dict(win.genres())
    assert gs["House"] >= 2 and gs["Techno"] == 1 and "house" not in gs                  # one spelling per genre
    assert list(gs)[0] == max(gs, key=gs.get)                                            # the biggest first
    win._genre_menu()
    labels = [a.text() for a in win._open_popup.actions() if not a.isSeparator()]
    assert labels[0] == "All genres" and any(x.startswith("Techno  (1)") for x in labels)
    win._open_popup.close()
    win.open_genre("Techno")
    assert [t.id for t in win.songs_pane.tmodel.tracks] == [t2.id]
    assert win.page.chip.isVisible() and win.page.chip.text() == "Genre: Techno"
    assert win.page.genre_btn.text() == "Techno"
    win.page.chip.click() if hasattr(win.page.chip, "click") else win.clear_filter()
    win.clear_filter()
    assert win.filter is None and len(win.songs_pane.tmodel.tracks) == len(win.cache.tracks)
    win.close()
