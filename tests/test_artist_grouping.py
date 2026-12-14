"""Group artists by (main artist / album artist / as tagged), featured artists, the exception lists, search and the
Settings round trip. Synthetic tracks only; display only (no tag, file or database is touched)."""
import time

import pytest
from PySide6.QtWidgets import QApplication

from moum_player.library import artist_credit as ac
from moum_player.library.artist_credit import ArtistRules, BUILTIN_DONT_SPLIT
from moum_player.library.cache import LibraryCache, album_display_artist, main_artist
from moum_player.library.models import OK, LibraryData, Track
from moum_player.settings import Settings, clean_name_list
from moum_player.ui import i18n
from moum_player.ui.i18n_ja import JA
from test_p2_ui import build


@pytest.fixture(autouse=True)
def _default_rules():
    yield
    ac.set_active_rules(None)             # the album rule is global: never leak a test's exceptions


def credit(name, rules=None):
    c = (rules or ArtistRules()).parse(name)
    return c.main, list(c.featured)


# ---- the parser -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name,main,feats", [
    ("Avicii feat. Aloe Blacc", "Avicii", ["Aloe Blacc"]),
    ("Avicii feat Aloe Blacc", "Avicii", ["Aloe Blacc"]),
    ("Avicii FEAT. Audra Mae", "Avicii", ["Audra Mae"]),
    ("Avicii ft. Audra Mae", "Avicii", ["Audra Mae"]),
    ("Avicii ft Audra Mae", "Avicii", ["Audra Mae"]),
    ("Avicii featuring Audra Mae", "Avicii", ["Audra Mae"]),
    ("Avicii with Audra Mae", "Avicii", ["Audra Mae"]),
    ("Avicii vs. Audra Mae", "Avicii", ["Audra Mae"]),
    ("Avicii vs Audra Mae", "Avicii", ["Audra Mae"]),
    ("Avicii x Audra Mae", "Avicii", ["Audra Mae"]),
    ("Avicii X Audra Mae", "Avicii", ["Audra Mae"]),
    ("宇多田ヒカル×椎名林檎", "宇多田ヒカル", ["椎名林檎"]),
    ("Avicii (feat. Aloe Blacc)", "Avicii", ["Aloe Blacc"]),
    ("Avicii [ft. Aloe Blacc]", "Avicii", ["Aloe Blacc"]),
    ("Avicii（feat. Aloe Blacc）", "Avicii", ["Aloe Blacc"]),
    ("Avicii (with Aloe Blacc)", "Avicii", ["Aloe Blacc"]),
    ("A (Live) feat. B", "A (Live)", ["B"]),
    ("A feat. B & C, D", "A", ["B", "C", "D"]),
    ("A feat. B and C", "A", ["B", "C"]),
    ("A feat. B x C", "A", ["B", "C"]),
    ("A feat. B、C", "A", ["B", "C"]),
    ("A (feat. B & C)", "A", ["B", "C"]),
    ("A feat. B feat. C", "A", ["B", "C"]),
    ("A feat. a", "A", []),                      # the main artist is not its own guest
    ("A feat. B & b", "A", ["B"]),
    ("  A   feat.   B  ", "A", ["B"]),
    # no keyword: "&" and "," stay inside the name
    ("Simon & Garfunkel", "Simon & Garfunkel", []),
    ("Earth, Wind & Fire", "Earth, Wind & Fire", []),
    ("Eddie & Chris Martin", "Eddie & Chris Martin", []),
    ("A, B", "A, B", []),
    ("A、B", "A、B", []),
    ("A and B", "A and B", []),
    # words that only look like keywords
    ("Alex", "Alex", []),
    ("Max Roach", "Max Roach", []),
    ("Fox", "Fox", []),
    ("Malcolm X feat. Y", "Malcolm X", ["Y"]),
    ("Planet X & Y", "Planet X & Y", []),
    ("Brand X with Z", "Brand X", ["Z"]),
    ("Foo x X Ambassadors", "Foo", ["X Ambassadors"]),
    ("A feat. (G)I-DLE", "A", ["(G)I-DLE"]),
    ("MAN WITH A MISSION", "MAN WITH A MISSION", []),
    ("A (feat. B) [Live]", "A", ["B"]),
    ("X JAPAN", "X JAPAN", []),
    ("Withers", "Withers", []),
    ("feat. B", "feat. B", []),
    # empty
    ("", "", []),
    ("   ", "", []),
])
def test_parser(name, main, feats):
    assert credit(name) == (main, feats)


def test_builtin_names_stay_whole():
    for n in BUILTIN_DONT_SPLIT:
        assert credit(n) == (n, [])
    assert credit("Lil Nas X feat. Billy Ray Cyrus") == ("Lil Nas X", ["Billy Ray Cyrus"])
    assert credit("A feat. Tyler, the Creator") == ("A", ["Tyler, the Creator"])
    assert credit("A feat. Earth, Wind & Fire & B") == ("A", ["Earth, Wind & Fire", "B"])
    assert credit("kids see ghosts") == ("kids see ghosts", [])
    assert 10 <= len(BUILTIN_DONT_SPLIT) <= 40                # modest on purpose


def test_user_dont_split():
    assert credit("Foo x Bar") == ("Foo", ["Bar"])
    r = ArtistRules(dont_split=["foo  X bar"])
    assert credit("Foo x Bar", r) == ("Foo x Bar", [])
    assert credit("Foo x Bar feat. C", r) == ("Foo x Bar", ["C"])
    assert credit("C feat. Foo x Bar", r) == ("C", ["Foo x Bar"])
    assert credit("Foo x Baz", r) == ("Foo", ["Baz"])        # only that name


def test_user_also_split():
    assert credit("Eddie & Chris Martin") == ("Eddie & Chris Martin", [])
    r = ArtistRules(also_split=["Eddie & Chris Martin"])
    assert r.parse("Eddie & Chris Martin") == ac.Credit("Eddie", ("Chris Martin",))
    assert r.parse("EDDIE  &  chris martin") == ac.Credit("EDDIE", ("chris martin",))
    assert credit("Eddie & Someone Else", r) == ("Eddie & Someone Else", [])        # exact credits only
    r2 = ArtistRules(also_split=["A & B, C feat. D"])
    assert r2.parse("A & B, C feat. D") == ac.Credit("A", ("B", "C", "D"))


def test_also_split_beats_builtin_but_dont_split_beats_both():
    assert credit("Simon & Garfunkel", ArtistRules(also_split=["Simon & Garfunkel"])) == ("Simon", ["Garfunkel"])
    both = ArtistRules(dont_split=["X & Y"], also_split=["X & Y"])
    assert credit("X & Y", both) == ("X & Y", [])


def test_main_artist_shares_the_parser():
    # the album page's rule: the same cut at guest markers (and the wider cut as its last resort)
    assert main_artist("Skrillex feat. Sirah", True) == "Skrillex"
    assert main_artist("Skrillex with Sirah", True) == "Skrillex"
    assert main_artist("Earth, Wind & Fire", True) == "Earth, Wind & Fire"
    assert main_artist("Foo, Bar & Baz") == "Foo" and main_artist("Foo, Bar & Baz", True) == "Foo, Bar & Baz"
    assert main_artist("") == "" and main_artist("  ", True) == ""
    ac.set_active_rules(ArtistRules(dont_split=["Tyler, the Creator"]))
    assert main_artist("Tyler, the Creator") == "Tyler, the Creator"
    assert main_artist("Tyler, the Creator feat. A") == "Tyler, the Creator"
    # the Artists page and the album page agree on who the lead artist is
    for n in ("Avicii feat. Aloe Blacc", "A (feat. B)", "A x B", "Simon & Garfunkel"):
        assert ac.parse_credit(n).main == main_artist(n, True)


def test_album_display_artist_keeps_working():
    ts = [Track(1, "a", artist="Avicii feat. Aloe Blacc", album="X"), Track(2, "b", artist="Avicii feat. Audra Mae", album="X"),
          Track(3, "c", artist="Avicii", album="X")]
    assert album_display_artist(ts) == "Avicii"
    ts[0].album_artist = "Various Artists"
    assert album_display_artist(ts) == "Various Artists"


# ---- the three modes --------------------------------------------------------------------------------------------------
def lib():
    rows = [
        ("Levels", "Avicii", "True", "", 1), ("Wake Me Up", "Avicii feat. Aloe Blacc", "True", "", 2),
        ("Hey Brother", "AVICII", "True", "", 3), ("Addicted", "Avicii feat. Audra Mae", "Stories", "", 1),
        ("Heaven", "Eddie & Chris Martin", "Stories", "", 2),
        ("Duet", "Avicii ft. Aloe Blacc & Audra Mae", "Stories", "", 3),
        ("Mrs. Robinson", "Simon & Garfunkel", "Bookends", "Simon & Garfunkel", 1),
        ("America", "Simon & Garfunkel", "Bookends", "Simon & Garfunkel", 2),
        ("Solo", "Aloe Blacc", "Lift", "", 1),
        ("Hit", "Various Guy feat. Solo Guest", "Hits", "Various Artists", 1),
        ("Hit 2", "Other Guy", "Hits", "Various Artists", 2),
        ("Nameless", "", "", "", 1),
    ]
    ts = [Track(i + 1, f"C:/m/{i}.flac", title=t, artist=a, album=al, album_artist=aa, track_number=n)
          for i, (t, a, al, aa, n) in enumerate(rows)]
    c = LibraryCache(LibraryData(status=OK, tracks=ts))
    return c


def names(c):
    return [a.name for a in c.artists()]


def test_mode_main_artist():
    c = lib()
    assert c.artist_mode == "main"
    got = names(c)
    assert got[-1] == "" and "Avicii feat. Aloe Blacc" not in got       # the song without an artist goes last
    got = [n for n in got if n]
    assert got == ["Aloe Blacc", "Audra Mae", "Avicii", "Eddie & Chris Martin", "Other Guy", "Simon & Garfunkel",
                   "Solo Guest", "Various Guy"]
    assert c.artist_count() == len(c.artists())


def test_mode_main_artist_counts_and_featured_own_the_song():
    c = lib()
    av = c.artist_entry("avicii")
    assert av.name == "Avicii"                                  # commonest spelling of Avicii / AVICII
    assert sorted(t.title for t in av.tracks) == ["Addicted", "Duet", "Hey Brother", "Levels", "Wake Me Up"]
    assert av.album_count == 2
    aloe = c.artist_entry("Aloe Blacc")                         # a feat. guest owns the song and counts it
    assert sorted(t.title for t in aloe.tracks) == ["Duet", "Solo", "Wake Me Up"] and aloe.album_count == 3
    audra = c.artist_entry("Audra Mae")
    assert sorted(t.title for t in audra.tracks) == ["Addicted", "Duet"] and audra.album_count == 1
    assert not hasattr(audra, "appears_on") and not hasattr(c, "artist_appears_on")
    assert len(c.artist_tracks("Audra Mae")) == 2
    assert len(c.artist_entry("Simon & Garfunkel").tracks) == 2
    assert c.artist_entry("Nobody") is None and c.artist_tracks("Nobody") == []


def test_mode_album_artist_and_tag():
    c = lib()
    c.set_artist_grouping("album_artist")
    got = names(c)
    assert "Various Artists" in got and "Aloe Blacc" in got and "Avicii" in got
    assert "Various Guy" not in got and "Other Guy" not in got and "Audra Mae" not in got
    va = c.artist_entry("various artists")
    assert sorted(t.title for t in va.tracks) == ["Hit", "Hit 2"]
    assert len(c.artist_entry("Simon & Garfunkel").tracks) == 2
    assert c.artist_count() == len(c.artists())
    c.set_artist_grouping("tag")
    got = names(c)
    assert "Avicii feat. Aloe Blacc" in got and "Eddie & Chris Martin" in got and "Avicii" in got
    assert c.artist_entry("avicii") is not None and len(c.artist_entry("Avicii").tracks) == 2     # Avicii + AVICII
    assert c.artist_count() == len(c.artists()) == len({t.artist.casefold() for t in c.tracks})
    assert c.set_artist_grouping("nonsense") is True and c.artist_mode == "main"     # unknown: the default
    assert c.set_artist_grouping("main") is False


def test_also_split_changes_the_list_and_albums():
    c = lib()
    assert c.artist_entry("Chris Martin") is None and c.artist_entry("Eddie & Chris Martin")
    assert c.set_artist_grouping("main", also_split=["Eddie & Chris Martin"])
    cm = c.artist_entry("Chris Martin")
    assert [t.title for t in cm.tracks] == ["Heaven"]        # a collaboration: theirs too
    assert [t.title for t in c.artist_entry("Eddie").tracks] == ["Heaven"]
    assert c.artist_entry("Eddie & Chris Martin") is None
    assert c.artist_count() == len(c.artists())
    assert c.set_artist_grouping("main", also_split=["Eddie & Chris Martin"]) is False     # nothing changed


def test_go_to_artist_name():
    c = lib()
    t = next(t for t in c.tracks if t.title == "Wake Me Up")
    assert c.artist_name_of(t) == "Avicii"
    c.set_artist_grouping("tag")
    assert c.artist_name_of(t) == "Avicii feat. Aloe Blacc"
    c.set_artist_grouping("album_artist")
    t = next(t for t in c.tracks if t.title == "Hit")
    assert c.artist_name_of(t) == "Various Artists"


def test_group_artists_of_a_subset():
    c = lib()
    sub = [t for t in c.tracks if t.title in ("Wake Me Up", "Solo")]
    assert [a.name for a in c.group_artists(sub)] == ["Aloe Blacc", "Avicii"]


# ---- search ----------------------------------------------------------------------------------------------------------
def test_search_finds_songs_where_the_artist_is_featured():
    c = lib()
    assert sorted(t.title for t in c.search("audra")) == ["Addicted", "Duet"]
    assert sorted(t.title for t in c.search("ALOE blacc")) == ["Duet", "Solo", "Wake Me Up"]
    assert [t.title for t in c.search("various artists")] == ["Hit", "Hit 2"]          # the album artist is searched too


# ---- performance -----------------------------------------------------------------------------------------------------
def test_grouping_5000_songs_is_fast():
    ts = []
    for i in range(5000):
        a = i % 700
        credit_ = f"Artist {a}" + (f" feat. Guest {i % 90} & Other {i % 40}" if i % 3 == 0 else
                                   (f" & Pal {a}" if i % 3 == 1 else ""))
        ts.append(Track(i + 1, f"C:/m/{i}.flac", title=f"s{i}", artist=credit_, album=f"Album {i // 12}",
                        track_number=i % 12))
    c = LibraryCache(LibraryData(status=OK, tracks=ts))
    t0 = time.perf_counter()
    n = c.artist_count()
    arts = c.artists()
    dt = time.perf_counter() - t0
    assert n == len(arts) > 700
    assert dt < 0.6, dt
    t0 = time.perf_counter()
    assert c.artists() is arts and c.artist_entry("Artist 5") is not None            # cached: not regrouped
    assert time.perf_counter() - t0 < 0.01


# ---- settings --------------------------------------------------------------------------------------------------------
def test_settings_validation_and_round_trip(tmp_path):
    p = tmp_path / "s.json"
    s = Settings(p)
    assert s.get("artist_grouping") == "main" and s.get("artist_dont_split") == [] and s.get("artist_also_split") == []
    s.set("artist_grouping", "album_artist")
    s.set("artist_dont_split", ["Tyler, the Creator", "  lil   nas x ", "LIL NAS X", "", 5, None])
    s.set("artist_also_split", ["Eddie & Chris Martin"])
    assert s.save()
    s2 = Settings(p)
    assert s2.get("artist_grouping") == "album_artist"
    assert s2.get("artist_dont_split") == ["Tyler, the Creator", "lil nas x"]
    assert s2.get("artist_also_split") == ["Eddie & Chris Martin"]
    p.write_text('{"artist_grouping": "bogus", "artist_dont_split": "x", "artist_also_split": [1, " a  b ", "A B"]}',
                 encoding="utf-8")
    s3 = Settings(p)
    assert s3.get("artist_grouping") == "main" and s3.get("artist_dont_split") == []
    assert s3.get("artist_also_split") == ["a b"]
    assert len(clean_name_list([f"n{i}" for i in range(900)])) == 500
    assert len(clean_name_list(["x" * 900])[0]) == 200


# ---- the window --------------------------------------------------------------------------------------------------------
def load(win, tracks=None):
    c = lib() if tracks is None else None
    ts = c.tracks if c else tracks
    win.cache.load(LibraryData(status=OK, tracks=ts))
    win.view, win.filter = "artists", None
    win._refresh_sidebar()
    win.refresh()
    QApplication.processEvents()


def titles(win):
    return [c.title for c in win.grid.cmodel.cards]


def test_artists_page_and_detail_featured_own_the_song(qtbot, tmp_path):
    win = build(qtbot)
    load(win)
    cards = {c.title: c for c in win.grid.cmodel.cards}
    assert "Avicii feat. Aloe Blacc" not in cards and "Audra Mae" in cards
    assert win.cache.artist_count() == len(cards)
    assert cards["Avicii"].sub == "2 albums · 5 songs"
    assert cards["Aloe Blacc"].sub == "3 albums · 3 songs"
    assert cards["Audra Mae"].sub == "1 album · 2 songs"
    win.open_artist("Aloe Blacc")
    QApplication.processEvents()
    tm = win.songs_pane.tmodel
    assert sorted(t.title for t in tm.tracks) == ["Duet", "Solo", "Wake Me Up"]
    assert not hasattr(tm, "bands")                                # no "Appears on" section any more
    win.open_artist("Audra Mae")                                   # a featured artist: the songs are her own
    assert sorted(t.title for t in win.songs_pane.tmodel.tracks) == ["Addicted", "Duet"]
    # the search stays inside the artist
    win.open_artist("Aloe Blacc")
    win._q = "duet"
    win.refresh()
    assert [t.title for t in win.songs_pane.tmodel.tracks] == ["Duet"]


def test_search_in_the_artists_grid_finds_featured_artists(qtbot):
    win = build(qtbot)
    load(win)
    win._q = "audra"
    win.refresh()
    # Avicii has the songs; Audra Mae only features; Aloe Blacc shares a song with her
    assert sorted(titles(win)) == ["Aloe Blacc", "Audra Mae", "Avicii"]


def test_changing_the_setting_refreshes_the_artists_page_at_once(qtbot):
    win = build(qtbot)
    load(win)
    assert "Audra Mae" in titles(win)
    win.set_setting("artist_grouping", "tag")
    assert "Avicii feat. Aloe Blacc" in titles(win) and "Audra Mae" not in titles(win)
    assert win.cache.artist_mode == "tag"
    win.set_setting("artist_grouping", "album_artist")
    assert "Various Artists" in titles(win)
    win.set_setting("artist_grouping", "main")
    win.set_setting("artist_also_split", ["Eddie & Chris Martin"])
    assert "Chris Martin" in titles(win) and "Eddie & Chris Martin" not in titles(win)
    win.set_setting("artist_dont_split", ["Aloe Blacc & Audra Mae"])
    assert "Aloe Blacc & Audra Mae" in titles(win)
    assert Settings().get("artist_also_split") == ["Eddie & Chris Martin"]     # saved at once
    # the grouping read at start-up
    s = Settings()
    win2 = build(qtbot, s)
    assert win2.cache.artist_mode == "main" and win2.cache.rules.also_split == win.cache.rules.also_split


def test_changing_the_grouping_on_an_artist_page_leaves_it_cleanly(qtbot):
    win = build(qtbot)
    load(win)
    win.open_artist("Audra Mae")
    win.set_setting("artist_grouping", "tag")                      # Audra Mae is gone in this mode
    assert win.filter is None and win.view == "artists"


def test_go_to_artist_uses_the_grouping(qtbot):
    win = build(qtbot)
    load(win)
    t = next(t for t in win.cache.tracks if t.title == "Wake Me Up")
    win.open_artist(win.cache.artist_name_of(t))
    assert win.filter == ("artist", "Avicii") and len(win.songs_pane.tmodel.tracks) == 5


def test_source_page_artist_count_uses_the_grouping(qtbot):
    win = build(qtbot)
    load(win)
    for t in win.cache.tracks:
        t.source = "bandcamp" if t.title in ("Wake Me Up", "Solo") else ""
    win.open_source("bandcamp")
    win.set_source_view("artists")
    assert sorted(titles(win)) == ["Aloe Blacc", "Avicii"]


def test_exceptions_panel_saves_and_applies(qtbot):
    win = build(qtbot)
    load(win)
    win.open_artist_exceptions()
    panel = win.overlay.panel
    panel.dont_box.setPlainText("Aloe Blacc & Audra Mae\n\n  Tyler,   the Creator ")
    panel.also_box.setPlainText("Eddie & Chris Martin")
    assert panel.lines(panel.dont_box) == ["Aloe Blacc & Audra Mae", "Tyler, the Creator"]
    panel.save_btn.click()
    assert win.overlay is None
    assert win.settings.get("artist_dont_split") == ["Aloe Blacc & Audra Mae", "Tyler, the Creator"]
    assert win.settings.get("artist_also_split") == ["Eddie & Chris Martin"]
    assert "Chris Martin" in titles(win)
    win.open_artist_exceptions()                                   # Cancel changes nothing
    win.overlay.panel.dont_box.setPlainText("")
    win.overlay.panel.cancel_btn.click()
    assert win.settings.get("artist_dont_split") == ["Aloe Blacc & Audra Mae", "Tyler, the Creator"]


def test_settings_library_rows(qtbot):
    win = build(qtbot)
    win.open_settings("library")
    p = win.settings_panel()
    assert "Group artists by" in p.controls and "Artist name exceptions" in p.controls
    p.controls["Group artists by"].choice            # the pill shows the current choice
    assert p.controls["Group artists by"].choice == "main"
    win.set_setting("artist_grouping", "tag")
    p.show_section("library")
    assert p.controls["Group artists by"].choice == "tag"
    p.controls["Artist name exceptions"].click()
    assert win.overlay is not None and win.overlay.panel.dont_box is not None
    win.overlay.panel.cancel_btn.click()
    assert win.overlay is None


# ---- Japanese --------------------------------------------------------------------------------------------------------
NEW = ["Group artists by", "Main artist", "Album artist", "As tagged", "Artist name exceptions",
       "Artist name exceptions…", "Display only", "Songs, tags and files are never changed.", "DON'T SPLIT", "Don't split",
       "ALSO SPLIT ON", "Also split on", "Already built in: {names}", "Names that must not be split, and credits to split. One name per line.",
       "Names that stay one artist, one per line. Example: Tyler, the Creator"]


def test_every_new_string_has_japanese():
    for k in NEW:
        assert JA.get(k), k
    assert JA["Display only"] == "表示だけの設定" and JA["Group artists by"] == "アーティスト一覧のまとめ方" and JA["Artist name exceptions…"] == "アーティスト名の例外…"
    assert "Appears on" not in JA and "Appears on {n:,} songs" not in JA
    assert JA["Main artist"] == "メインのアーティスト" and JA["As tagged"] == "タグのまま"


def test_japanese_ui_has_no_english_leaks_here(qtbot):
    win = build(qtbot)
    win.set_language("ja")
    i18n.clear_missing()
    load(win)
    cards = {c.title: c for c in win.grid.cmodel.cards}
    assert cards["Aloe Blacc"].sub == "3枚のアルバム · 3曲"
    assert cards["Audra Mae"].sub == "1枚のアルバム · 2曲"
    win.open_artist("Aloe Blacc")
    win.open_settings("library")
    win.open_artist_exceptions()
    panel = win.overlay.panel
    assert panel.save_btn.text() == "保存"
    win.overlay.panel.cancel_btn.click()
    assert not [m for m in i18n.missing() if "rtist" in m or "plit" in m], i18n.missing()


# ---- collaboration credits resolved with evidence from the whole library -------------------------------------------
def _lib(rows, **kw):
    ts = [Track(i + 1, f"C:/m/{i}.flac", title=f"s{i}", artist=a, album=al) for i, (a, al) in enumerate(rows)]
    c = LibraryCache(LibraryData(OK, "", ts))
    if kw:
        c.set_artist_grouping("main", **kw)
    return c


def test_collab_grouped_under_the_main_artist():
    rows = [("Fred again..", "A"), ("Fred again.. & Joy Anonymous", "B"), ("Fred again.., Duskus, Foo", ""),
            ("Fred again.., Skepta", "C"), ("Fred again..,", "A"), ("Fred again.. & サンファ", "D"),
            ("Frost Children", "E"), ("Frost Children & Ninajirachi", "E"), ("Frost Children, DJH", "F"),
            ("G Jones, Ashelyy", "G"), ("G Jones", "G"), ("Golden Vessel & rei so la", "H")]
    c = _lib(rows)
    names = {a.name for a in c.artists()}
    assert not any(n.startswith(("Fred again.., ", "Fred again.. &", "Frost Children &", "Frost Children,")) for n in names)
    assert {"Fred again..", "Frost Children", "Duskus", "Joy Anonymous", "Ninajirachi", "Ashelyy", "サンファ"} <= names
    fred = c.artist_entry("fred AGAIN..")
    assert len(fred.tracks) == 6 and fred.album_count == 4        # own + every collaboration + the "," artefact
    # a collaborator owns the song and counts it, like the lead
    assert [t.artist for t in c.artist_tracks("Ninajirachi")] == ["Frost Children & Ninajirachi"]
    assert c.artist_entry("Ninajirachi").album_count == 1 and len(c.artist_tracks("Ashelyy")) == 1
    assert [t.artist for t in c.artist_tracks("Joy Anonymous")] == ["Fred again.. & Joy Anonymous"]
    assert c.artist_entry("Golden Vessel & rei so la")               # nobody stands alone, two parts: kept whole
    assert c.artist_name_of(c.tracks[1]) == "Fred again.."          # "Go to artist": the lead
    assert c.artist_count() == len(c.artists())


def test_feat_and_collab_and_mixed_credits_all_own_the_song():
    c = _lib([("A", "x"), ("A feat. B", "y"), ("A with C", "y"), ("A & D", "z"), ("A & D feat. E", "z"), ("D", "z")])
    for who, n in (("A", 5), ("B", 1), ("C", 1), ("D", 3), ("E", 1)):
        assert len(c.artist_tracks(who)) == n, who
    assert [t.artist for t in c.artist_tracks("E")] == ["A & D feat. E"]
    assert c.artist_entry("A").album_count == 3 and c.artist_entry("B").album_count == 1


def test_collab_second_part_evidence_and_japanese():
    c = _lib([("宇多田ヒカル", "x"), ("椎名林檎、宇多田ヒカル", "y"), ("ふたり、だけ", "z")])
    assert [t.artist for t in c.artist_tracks("椎名林檎")] == ["椎名林檎、宇多田ヒカル"]
    assert len(c.artist_tracks("宇多田ヒカル")) == 2
    assert c.artist_entry("ふたり、だけ")                           # no evidence: whole


def test_duo_that_never_stands_alone_stays_whole():
    c = _lib([("Simon & Garfunkel", "a"), ("Paul Simon", "b"), ("Hall & Oates", "c")])
    assert {a.name for a in c.artists()} == {"Simon & Garfunkel", "Paul Simon", "Hall & Oates"}
    r = ArtistRules(builtin=())                                   # builtin names off: exact part match only
    r.set_library(["Paul Simon", "Simon & Garfunkel"])
    assert r.resolve("Simon & Garfunkel") == ac.Credit("Simon & Garfunkel")
    r.set_library(["Garfunkel", "Simon & Garfunkel"])
    assert r.resolve("Simon & Garfunkel") == ac.Credit("Simon", ("Garfunkel",))


def test_three_comma_parts_split_without_evidence():
    c = _lib([("A, B, C", "x"), ("D, E", "x"), ("F & G & H", "x"), ("I, J & K", "x")])
    assert {a.name for a in c.artists()} == {"A", "B", "C", "D, E", "F & G & H", "I, J & K"}
    assert len(c.artist_tracks("C")) == 1


def test_dont_split_beats_collab_and_also_split_applies():
    rows = [("Tyler, the Creator", "a"), ("Tyler, the Creator, Frank Ocean, Kali", "b"), ("Kali", "b"),
            ("My, Band", "c"), ("My", "c"), ("X & Y", "d"), ("X", "d")]
    c = _lib(rows)
    assert {a.name for a in c.artists()} == {"Kali", "My", "Band", "Tyler, the Creator", "X", "Y", "Frank Ocean"}
    assert len(c.artist_tracks("Tyler, the Creator")) == 2 and len(c.artist_tracks("Frank Ocean")) == 1
    c = _lib(rows, dont_split=["My, Band", "X & Y"])
    assert {a.name for a in c.artists()} == {"Kali", "My", "My, Band", "Tyler, the Creator", "X", "X & Y", "Frank Ocean"}
    c = _lib([("P & Q", "a")], also_split=["P & Q"])
    assert len(c.artist_tracks("Q")) == 1 and len(c.artist_tracks("P")) == 1


def test_collab_trailing_comma_dots_and_case():
    r = ArtistRules()
    assert credit("Fred again..,", r) == ("Fred again..", [])
    r.set_library(["fred  AGAIN..", "Fred again.. & X"])
    assert credit("Fred again.. & X", r) == ("Fred again.. & X", [])       # parse() alone is unchanged
    assert r.resolve("Fred again.. & X") == ac.Credit("Fred again..", ("X",))
    assert r.resolve("FRED AGAIN..  ＆  Y").main == "FRED AGAIN.."
    assert r.resolve("Fred again.. and Z feat. W") == ac.Credit("Fred again..", ("Z", "W"))


def test_album_page_uses_the_same_evidence():
    c = _lib([("Main", "Al"), ("Main & X", "Al"), ("Main, X, Y", "Al"), ("Main feat. Z", "Al")])
    assert c.albums()[0].artist == "Main"
    assert main_artist("Main & X", True) == "Main"


def test_artist_with_songs_but_empty_album_counts_no_albums(qtbot):
    c = _lib([("Main", "A"), ("Main, Duskus, Foo", ""), ("Main & Q", "  ")])
    main = c.artist_entry("Main")
    assert len(main.tracks) == 3 and main.album_count == 1
    only = _lib([("Solo", "")]).artist_entry("Solo")
    assert only.album_count == 0 and len(only.tracks) == 1
    win = build(qtbot)                                              # the card never reads "0 albums"
    win.cache.load(LibraryData(OK, "", [Track(1, "C:/m/1.flac", title="s", artist="Solo", album=""),
                                        Track(2, "C:/m/2.flac", title="t", artist="Duo", album="X")]))
    win.view, win.filter = "artists", None
    cards = {x.title: x for x in win._cards()}
    assert cards["Solo"].sub == "1 song" and cards["Duo"].sub == "1 album · 1 song"


def test_collab_resolution_is_fast():
    rows = []
    for i in range(1000):
        rows += [(f"Artist {i}", "a"), (f"Artist {i} & Guest {i}", "b"), (f"Artist {i}, G{i}, H{i}", "c"),
                 (f"Duo {i} & Two {i}", "d"), (f"Artist {i} feat. Z", "e")]
    t0 = time.perf_counter()
    c = _lib(rows)
    n = len(c.artists())
    c.albums()
    assert time.perf_counter() - t0 < 1.0 and n > 1000
