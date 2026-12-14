"""Official song titles from iTunes / Deezer by barcode (library/store_tracks): parsing, matching, the album lookup's
title source and the CD import's use of them. Everything is mocked (no network)."""
from __future__ import annotations

from PySide6.QtWidgets import QLabel

from fake_cd import FakeBackend, FakeFetcher, release_json, small_toc
from moum_player.library import album_lookup as al
from moum_player.library import cd_meta, cover_fetch
from moum_player.library import store_tracks as st
from moum_player.library.cd_meta import TrackMeta
from moum_player.library.models import Track
from moum_player.ui import cd_import_window, i18n

BC = "075679635037"


def it_row(disc, num, name, ms=200000, **kw):
    return {"wrapperType": "track", "kind": "song", "discNumber": disc, "trackNumber": num, "trackName": name,
            "trackTimeMillis": ms, "artistName": "Charli xcx", **kw}


def itunes(rows):
    return {"resultCount": len(rows) + 1, "results": [{"wrapperType": "collection", "collectionName": "x"}] + rows}


def deezer(titles, secs=200, artist="チャーリー・エックスシーエックス"):
    return {"id": 1, "title": "x", "artist": {"name": artist},
            "tracks": {"data": [{"title": t, "duration": secs, "artist": {"name": artist}} for t in titles]}}


class Stores:
    """iTunes lookups by store country and Deezer by UPC; everything else falls through to `base` (or a LookupError)."""

    def __init__(self, it=None, dz=None, base=None):
        self.it, self.dz, self.base = it or {}, dz, base
        self.log = []

    def get_json(self, url, params=None):
        self.log.append((url, dict(params or {})))
        if url == cover_fetch.ITUNES_LOOKUP_URL:
            r = self.it.get((params or {}).get("country", ""))
            if r is None:
                return {"resultCount": 0, "results": []}
            return r
        if url.endswith("/tracks") and url.startswith("https://api.deezer.com/album/"):
            return {"data": [{"title": f"T{i}", "duration": 5} for i in range(1, 31)]}
        if url.startswith("https://api.deezer.com/album/upc:"):
            if self.dz is None:
                return {"error": {"type": "DataException", "code": 800}}
            return self.dz
        if self.base is not None:
            return self.base.get_json(url, params)
        raise LookupError(url)

    def get_bytes(self, url):
        raise LookupError(url)


def mb(n_disc1, n_disc2=0, titles=None, secs=200.0):
    out = []
    for d, n in ((1, n_disc1), (2, n_disc2)):
        for k in range(1, n + 1):
            i = len(out)
            name = (titles or {}).get(i, f"Song {i + 1}")
            out.append(TrackMeta(k, name, "", secs, "", d))
    return out


# ---- parsing ---------------------------------------------------------------------------------------------------------
def test_itunes_rows_become_disc_track_title_and_length_and_the_collection_row_is_skipped():
    f = Stores({"": itunes([it_row(1, 1, "360 featuring robyn & yung lean", 181500), it_row(2, 1, "360", 180000)])})
    [lst] = st.itunes_lists(BC, f)
    assert [(t.disc, t.number, t.title, t.seconds) for t in lst.tracks] == [
        (1, 1, "360 featuring robyn & yung lean", 181.5), (2, 1, "360", 180.0)]
    url, params = f.log[0]
    assert params == {"upc": BC, "entity": "song", "limit": 200}
    assert st.itunes_lists("123", f) == [] and len(f.log) == 1                 # a bad barcode sends nothing


def test_deezer_titles_have_no_disc_and_the_artist_is_never_read():
    lst = st.deezer_list(BC, Stores(dz=deezer(["A", "B"])))
    assert [(t.disc, t.number, t.title, t.seconds) for t in lst.tracks] == [(0, 1, "A", 200.0), (0, 2, "B", 200.0)]
    assert not any("artist" in k for t in lst.tracks for k in vars(t))
    assert st.deezer_list(BC, Stores(dz=None)) is None


def test_fetch_lists_tries_the_release_store_then_the_default_then_deezer_and_never_raises():
    f = Stores({"jp": itunes([it_row(1, 1, "カタカナ")]), "": itunes([it_row(1, 1, "Katakana")])}, deezer(["Katakana"]))
    lists = st.fetch_lists(BC, f, ["jp", ""])
    assert [(x.source, x.country) for x in lists] == [("itunes", "jp"), ("itunes", ""), ("deezer", "")]
    assert [p.get("country") for u, p in f.log[:2]] == ["jp", None]

    class Boom:
        def get_json(self, *a, **k):
            raise RuntimeError("broken")

    assert st.fetch_lists(BC, Boom(), [""]) == [] and st.fetch_lists("", f, [""]) == []


# ---- matching --------------------------------------------------------------------------------------------------------
def test_match_by_disc_and_number_confirmed_by_the_length():
    tracks = mb(2, 2)
    lst = st.StoreList("itunes", "", [st.StoreTrack(d, k, f"Store {d}-{k}", 200.5) for d in (1, 2) for k in (1, 2)])
    got = st.match(tracks, lst)
    assert {i: s.title for i, s in got.items()} == {0: "Store 1-1", 1: "Store 1-2", 2: "Store 2-1", 3: "Store 2-2"}
    lst.tracks[0].seconds = 260.0                       # a very different length is not this track, numbers or not
    assert 0 not in st.match(tracks, lst)


def test_counts_differ_a_store_with_an_extra_track_is_matched_by_title_where_the_numbers_shift():
    tracks = mb(3, titles={0: "A", 1: "B", 2: "C"}, secs=0)               # MusicBrainz: no lengths
    lst = st.StoreList("itunes", "", [st.StoreTrack(1, 1, "Extra intro", 0), st.StoreTrack(1, 2, "A featuring X", 0),
                                      st.StoreTrack(1, 3, "B (feat. Y)", 0), st.StoreTrack(1, 4, "C", 0)])
    got = {i: s.title for i, s in st.match(tracks, lst).items()}
    assert got == {0: "A featuring X", 1: "B (feat. Y)", 2: "C"}
    t2 = mb(3, titles={0: "A", 1: "B", 2: "C"})                          # with lengths: they refuse the wrong numbers
    for t, secs in zip(t2, (200, 210, 220)):
        t.seconds = secs
    lst2 = st.StoreList("itunes", "", [st.StoreTrack(1, 1, "Intro", 90), st.StoreTrack(1, 2, "A featuring X", 200),
                                       st.StoreTrack(1, 3, "B", 211), st.StoreTrack(1, 4, "C", 219)])
    assert {i: s.title for i, s in st.match(t2, lst2).items()} == {0: "A featuring X", 1: "B", 2: "C"}


def test_another_edition_is_not_used_and_unsure_tracks_get_no_store_title():
    tracks = mb(4)
    other = st.StoreList("itunes", "", [st.StoreTrack(1, k, f"Other {k}", 100 + 30 * k) for k in range(1, 5)])
    assert st.match(tracks, other) == {}                                   # no length agrees: not this release
    mixed = st.StoreList("itunes", "", [st.StoreTrack(1, 1, "One", 200), st.StoreTrack(1, 2, "Two", 201),
                                        st.StoreTrack(1, 3, "Three", 199), st.StoreTrack(1, 4, "Four", 30)])
    assert sorted(st.match(tracks, mixed)) == [0, 1, 2]                    # the fourth is not confirmed


def test_a_list_without_discs_is_matched_by_position_over_all_discs():
    tracks = mb(2, 2)
    lst = st.StoreList("deezer", "", [st.StoreTrack(0, k, f"D{k}", 200) for k in range(1, 5)])
    assert {i: s.title for i, s in st.match(tracks, lst).items()} == {0: "D1", 1: "D2", 2: "D3", 3: "D4"}


def test_store_titles_are_used_as_given_the_release_country_store_first():
    tracks = mb(2)
    jp = st.StoreList("itunes", "jp", [st.StoreTrack(1, 1, "クラブ・クラシックス", 200), st.StoreTrack(1, 2, "Two", 200)])
    us = st.StoreList("itunes", "", [st.StoreTrack(1, 1, "Club classics", 200), st.StoreTrack(1, 2, "Two", 200)])
    # no script-based override: the release's own (JP) store wins, kana or not
    assert st.titles(tracks, [jp, us], "itunes") == {0: "クラブ・クラシックス", 1: "Two"}
    assert st.titles(tracks, [us, jp], "itunes") == {0: "Club classics", 1: "Two"}
    assert st.titles(tracks, [jp], "itunes") == {0: "クラブ・クラシックス", 1: "Two"}
    jtracks = [TrackMeta(1, "恋", "", 200.0, "", 1)]
    jp2 = st.StoreList("itunes", "jp", [st.StoreTrack(1, 1, "恋", 200)])
    us2 = st.StoreList("itunes", "", [st.StoreTrack(1, 1, "Koi", 200)])
    assert st.titles(jtracks, [jp2, us2], "itunes") == {0: "恋"}


# ---- the album lookup ------------------------------------------------------------------------------------------------
def test_default_source_is_the_store_and_a_store_title_equal_to_the_file_shows_no_change():
    rel = cd_meta.ReleaseMeta(title="brat", artist="Charli xcx", barcode=BC,
                              tracks=mb(3, titles={0: "360", 1: "Club classics", 2: "Guess"}))
    lists = [st.StoreList("itunes", "", [st.StoreTrack(1, 1, "360 featuring robyn & yung lean", 200),
                                         st.StoreTrack(1, 2, "Club classics featuring bb trickz", 200),
                                         st.StoreTrack(1, 3, "Guess", 200)]),
             st.StoreList("deezer", "", [st.StoreTrack(0, 1, "360 featuring robyn & yung lean", 200),
                                         st.StoreTrack(0, 2, "Club classics", 200), st.StoreTrack(0, 3, "Guess", 200)])]
    files = ["360 featuring robyn & yung lean", "Club classics featuring bb trickz", "Guess"]
    local = [Track(id=i + 1, path=f"/m/{i + 1:02d}.flac", title=files[i], artist="Charli xcx featuring Someone",
                   album="brat", duration=200.0, track_number=i + 1) for i in range(3)]
    ctx = al.make_context("k", "brat", "Charli xcx", local, read=lambda p: {})
    d = al.build_diff(ctx, rel, lists)
    assert d.sources == ["musicbrainz", "itunes", "deezer"] and d.source == "itunes"
    assert not any(f.key == "title" for td in d.tracks for f in td.fields)           # identical to the files: no change
    art = next(f for f in d.tracks[0].fields if f.key == "artist")
    assert art.proposed == "Charli xcx"                                              # MusicBrainz's artist
    m = al.build_diff(ctx, rel, lists, "musicbrainz")
    t = [f for td in m.tracks for f in td.fields if f.key == "title"]
    assert [(f.proposed, f.ticked) for f in t] == [("360", False), ("Club classics", False)]
    dz = al.build_diff(ctx, rel, lists, "deezer")
    t = [(f.current, f.proposed, f.ticked) for td in dz.tracks for f in td.fields if f.key == "title"]
    assert t == [("Club classics featuring bb trickz", "Club classics", False)]
    assert al.build_diff(ctx, rel, []).sources == ["musicbrainz"]


def test_store_titles_fill_a_song_without_a_title_and_a_store_miss_changes_nothing():
    rel = cd_meta.ReleaseMeta(title="b", artist="x", barcode=BC, tracks=mb(2, titles={0: "A", 1: "B"}))
    lists = [st.StoreList("itunes", "", [st.StoreTrack(1, 1, "A featuring Z", 200)])]          # one of two: 50 %
    local = [Track(id=1, path="/m/01.flac", title="", artist="x", album="b", duration=200.0, track_number=1),
             Track(id=2, path="/m/02.flac", title="Own title", artist="x", album="b", duration=200.0, track_number=2)]
    d = al.build_diff(al.make_context("k", "b", "x", local, read=lambda p: {}), rel, lists)
    t = {td.local.track_no: next((f for f in td.fields if f.key == "title"), None) for td in d.tracks}
    assert (t[1].proposed, t[1].ticked) == ("A featuring Z", True)                        # empty: ticked
    assert t[2] is None                                                                  # no store title: own title kept


def test_attach_stores_asks_the_barcode_of_the_best_candidates_once():
    cands = [al.Candidate(cd_meta.ReleaseMeta(barcode=BC, country="JP")),
             al.Candidate(cd_meta.ReleaseMeta(barcode=BC, country="JP")), al.Candidate(cd_meta.ReleaseMeta(barcode=""))]
    f = Stores({"jp": itunes([it_row(1, 1, "A")]), "": itunes([it_row(1, 1, "A")])}, deezer(["A"]))
    al.attach_stores(cands, f)
    assert len(f.log) == 3 and cands[0].stores is cands[1].stores and cands[2].stores == []


def _library(tmp_path, deck_db_path, titles):
    from p2_helpers import make_song
    from synth import make_deck_db

    rows = []
    for i, t in enumerate(titles):
        p = make_song(tmp_path / "m" / f"{i + 1:02d}.flac", t, "Charli xcx", "brat", track=i + 1)
        rows.append({"rel_path": str(p), "title": t, "artist": "Charli xcx", "album": "brat", "duration_sec": 1.0,
                     "track_number": i + 1, "file_format": "flac"})
    make_deck_db(deck_db_path, rows)


def test_the_title_source_choice_in_the_window_switches_the_comparison(qtbot, tmp_path, deck_db_path, monkeypatch):
    from test_album_lookup import MbFake, release, start
    from test_p2_ui import build

    from moum_player.library import cache
    from moum_player.ui import online_tools

    files = ["360 featuring robyn & yung lean", "Club classics featuring bb trickz", "Vogue step", "Bonus"]
    _library(tmp_path, deck_db_path, files)
    mbf = MbFake([release("r1", title="brat", katakana=False, country="US", barcode=BC)])
    it = itunes([it_row(1, i + 1, files[i], 1000) for i in range(4)])
    f = Stores({"us": it, "": it}, deezer(["360", "Club classics", "Vogue step", "Bonus"], secs=1, artist="Deezer Localized Artist"), base=mbf)
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    win = build(qtbot)
    key = cache.album_key(next(t for t in win.cache.tracks if t.album == "brat"))
    panel = start(win, [key])
    assert panel.diff.sources == ["musicbrainz", "itunes", "deezer"] and panel.diff.source == "itunes"
    assert panel.source_seg is not None and panel.source_seg.current == "itunes"
    assert not any(f_.key == "title" for td in panel.diff.tracks for f_ in td.fields)      # the files already say so
    panel.source_seg._pick("musicbrainz")
    t = [f_ for td in panel.diff.tracks for f_ in td.fields if f_.key == "title"]
    assert panel.diff.source == "musicbrainz" and t and not any(f_.ticked for f_ in t)
    assert any("Song titles already" in w.text() for w in panel.findChildren(QLabel))
    panel.source_seg._pick("deezer")
    assert panel.diff.source == "deezer" and panel.source_pick == "deezer"
    assert all("Deezer Localized" not in str(f_.proposed) for td in panel.diff.tracks for f_ in td.fields)   # no Deezer artist
    win.set_language("ja")
    win.close_overlay()
    i18n.clear_missing()
    panel = start(win, [key])
    assert "曲名の取得元" in [w.text() for w in panel.findChildren(QLabel)]
    assert i18n.missing() == set()
    win.close_overlay()


# ---- the CD import ---------------------------------------------------------------------------------------------------
def cd_fixture(country="JP"):
    toc = small_toc(3, secs=4)
    did = cd_meta.disc_id(toc)
    data = release_json(did, toc, barcode=BC)
    data["releases"][0]["country"] = country
    for t in data["releases"][0]["media"][0]["tracks"]:
        t["title"] = t["recording"]["title"] = ["360", "Club classics", "Guess"][t["position"] - 1]
    return toc, data


def test_cd_import_takes_the_store_titles_by_the_barcode_and_marks_the_source():
    toc, data = cd_fixture()
    rows = [it_row(1, 1, "360 featuring robyn & yung lean", 4000), it_row(1, 2, "Club classics featuring bb trickz", 4100),
            it_row(1, 3, "Guess featuring billie eilish", 3900)]
    f = Stores({"jp": itunes(rows), "": itunes(rows)}, deezer(["x"] * 3, 4), base=FakeFetcher(data))
    res = cd_meta.lookup(toc, f, use_cache=False)
    r = res.releases[0]
    assert [t.title for t in r.tracks] == ["360 featuring robyn & yung lean", "Club classics featuring bb trickz",
                                           "Guess featuring billie eilish"]
    assert r.title_source == "iTunes"
    assert [t.artist for t in r.tracks] == ["", "Guest", ""]                  # MusicBrainz's artists, not the store's
    assert (r.title, r.artist, r.label) == ("Fake Album", "Fake Artist", "Fake Label")


def test_cd_import_uses_the_jp_store_title_as_given_even_in_kana():
    toc, data = cd_fixture()
    jp = itunes([it_row(1, 1, "360", 4000), it_row(1, 2, "クラブ・クラシックス", 4000), it_row(1, 3, "Guess", 4000)])
    us = itunes([it_row(1, 1, "360", 4000), it_row(1, 2, "Club classics", 4000), it_row(1, 3, "Guess", 4000)])
    f = Stores({"jp": jp, "": us}, None, base=FakeFetcher(data))
    res = cd_meta.lookup(toc, f, use_cache=False)
    assert [t.title for t in res.releases[0].tracks] == ["360", "クラブ・クラシックス", "Guess"]


def test_cd_import_keeps_musicbrainz_when_no_store_matches_or_the_edition_differs():
    toc, data = cd_fixture()
    f = Stores({}, None, base=FakeFetcher(data))                              # the stores do not know the barcode
    r = cd_meta.lookup(toc, f, use_cache=False).releases[0]
    assert r.title_source == "" and [t.title for t in r.tracks] == ["360", "Club classics", "Guess"]
    other = itunes([it_row(1, k, f"Other {k}", 9000 + k * 1000) for k in (1, 2, 3)])     # a sibling edition: other lengths
    f2 = Stores({"jp": other, "": other}, None, base=FakeFetcher(data))
    r2 = cd_meta.lookup(toc, f2, use_cache=False).releases[0]
    assert r2.title_source == "" and [t.title for t in r2.tracks] == ["360", "Club classics", "Guess"]


def test_cd_import_never_strips_musicbrainz_titles_and_cd_text_only_fills_empty_ones():
    from moum_player.library.cdrom import CdText

    toc, data = cd_fixture()
    tr = data["releases"][0]["media"][0]["tracks"][0]
    tr["title"] = tr["recording"]["title"] = "Song (feat. X) [live]"
    r = cd_meta.lookup(toc, Stores({}, None, base=FakeFetcher(data)), use_cache=False).releases[0]
    assert r.tracks[0].title == "Song (feat. X) [live]"
    cd_meta.apply_cdtext(r, CdText(album="CDT", album_artist="CDT artist", titles={1: "CD-Text title", 3: "Third"}, artists={}))
    assert r.tracks[0].title == "Song (feat. X) [live]"                       # MusicBrainz wins


def test_the_cd_window_shows_the_store_title_note_in_japanese(qtbot, deck_db_path, monkeypatch):
    from synth import make_deck_db, random_tracks
    from test_cd_import import build

    make_deck_db(deck_db_path, random_tracks(3))
    toc, data = cd_fixture()
    rows = [it_row(1, 1, "360 featuring robyn & yung lean", 4000), it_row(1, 2, "Club classics", 4000),
            it_row(1, 3, "Guess", 4000)]
    f = Stores({"jp": itunes(rows), "": itunes(rows)}, None, base=FakeFetcher(data))
    cd_meta.clear_cache()
    win = build(qtbot, FakeBackend(toc))
    win.set_language("ja")
    monkeypatch.setattr(cd_import_window, "FETCHER", lambda: f)
    win.actions_by_name["import_cd"].trigger()
    w = win._cd_win
    qtbot.waitUntil(lambda: w.state in ("ready", "idle"), timeout=10000)
    assert w.rows[0].title.text() == "360 featuring robyn & yung lean"
    assert w.title_note.text() == "曲名は iTunes の表記です。" and not w.title_note.isHidden()
    w.close()
    cd_meta.clear_cache()


def test_one_barcode_with_two_itunes_albums_keeps_them_apart_and_takes_the_exact_edition():
    tracks = mb(2, 2)
    rows = [it_row(d, k, f"Old {d}-{k}", 200000, collectionId=1) for d in (1, 2) for k in (1, 2)]
    rows += [it_row(1, 3, "Old extra", 200000, collectionId=1)]
    rows += [it_row(d, k, f"New {d}-{k}", 200000, collectionId=2) for d in (1, 2) for k in (1, 2)]
    f = Stores({"": itunes(rows)})
    lists = st.fetch_lists(BC, f, [""])
    assert sorted(len(x.tracks) for x in lists if x.source == "itunes") == [4, 5]
    got = st.titles(tracks, lists, "itunes")
    assert got == {0: "New 1-1", 1: "New 1-2", 2: "New 2-1", 3: "New 2-2"}     # the edition with the same count wins


def test_deezer_albums_with_more_than_25_songs_are_read_in_full():
    data = deezer(["T%d" % i for i in range(1, 26)])
    data["nb_tracks"] = 30
    lst = st.deezer_list(BC, Stores(dz=data))
    assert len(lst.tracks) == 30 and lst.tracks[29].title == "T30" and lst.tracks[0].seconds == 5.0


def test_deezer_by_position_is_not_used_for_a_second_disc_read_alone():
    disc2 = [TrackMeta(k, f"Song {k}", "", 200.0, "", 2) for k in (1, 2, 3)]
    dz = st.StoreList("deezer", "", [st.StoreTrack(0, k, f"Disc one {k}", 200) for k in range(1, 6)])
    assert st.match(disc2, dz) == {}                       # the positions are disc 1's: lengths alone would be luck
    dz2 = st.StoreList("deezer", "", [st.StoreTrack(0, k, f"Song {k} featuring X", 200) for k in range(1, 6)])
    assert {i: t.title for i, t in st.match(disc2, dz2).items()} == {i: f"Song {i + 1} featuring X" for i in range(3)}


def test_region_codes_that_are_not_stores_are_not_asked():
    assert st.countries_for("XW") == [""] and st.countries_for("XE") == [""] and st.countries_for("JP") == ["jp", ""]


def test_a_japanese_artist_release_keeps_its_japanese_titles_in_the_cd_import():
    toc, data = cd_fixture()
    for t in data["releases"][0]["media"][0]["tracks"]:
        t["title"] = t["recording"]["title"] = ["恋", "愛", "夢"][t["position"] - 1]
    jp = itunes([it_row(1, 1, "恋", 4000), it_row(1, 2, "愛", 4000), it_row(1, 3, "夢", 4000)])
    us = itunes([it_row(1, 1, "Koi", 4000), it_row(1, 2, "Ai", 4000), it_row(1, 3, "Yume", 4000)])
    r = cd_meta.lookup(toc, Stores({"jp": jp, "": us}, None, base=FakeFetcher(data)), use_cache=False).releases[0]
    assert [t.title for t in r.tracks] == ["恋", "愛", "夢"]


def test_cd_import_with_only_the_jp_store_in_kana_takes_its_titles_as_given():
    toc, data = cd_fixture()
    kana = itunes([it_row(1, 1, "スリー・シックスティ", 4000), it_row(1, 2, "クラブ・クラシックス", 4000),
                   it_row(1, 3, "ゲス", 4000)])
    r = cd_meta.lookup(toc, Stores({"jp": kana}, None, base=FakeFetcher(data)), use_cache=False).releases[0]
    assert [t.title for t in r.tracks] == ["スリー・シックスティ", "クラブ・クラシックス", "ゲス"]
