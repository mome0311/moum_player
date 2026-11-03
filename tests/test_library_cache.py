from moum_player.library.cache import LibraryCache
from moum_player.library.models import OK, LibraryData, Playlist, Track


def mk(i, title, artist="", album="", **kw):
    return Track(id=i, path=f"C:/m/{i}.flac", title=title, artist=artist, album=album, **kw)


def cache(*tracks, playlists=()):
    return LibraryCache(LibraryData(status=OK, tracks=list(tracks), playlists=list(playlists)))


def test_search_and_of_terms_case_insensitive():
    c = cache(mk(1, "Blue Moon", "Frank", "Night"), mk(2, "Blue Sky", "Ella", "Day"), mk(3, "Red", "Frank"))
    assert [t.id for t in c.search("blue")] == [1, 2]
    assert [t.id for t in c.search("BLUE frank")] == [1]
    assert [t.id for t in c.search("frank")] == [1, 3]
    assert c.search("zzz") == []
    assert len(c.search("   ")) == 3


def test_search_japanese():
    c = cache(mk(1, "夜に駆ける", "YOASOBI"), mk(2, "Other"))
    assert [t.id for t in c.search("駆ける")] == [1]
    assert [t.id for t in c.search("yoasobi")] == [1]


def test_incremental_search_matches_full_search():
    c = cache(*[mk(i, f"song {i}", "a" if i % 2 else "b") for i in range(200)])
    c.search("song")
    inc = c.search("song 1")
    fresh = LibraryCache(LibraryData(status=OK, tracks=c.tracks)).search("song 1")
    assert [t.id for t in inc] == [t.id for t in fresh]
    # shrinking the query goes back to the full list
    assert len(c.search("song")) == 200
    assert len(c.search("s")) == 200


def test_title_fallback_to_filename_is_searchable():
    t = mk(1, "")
    t.path = "C:/m/Hidden Gem.wav"
    assert [x.id for x in cache(t).search("hidden")] == [1]


def test_sort_natural_and_directions():
    c = cache(mk(1, "Track 10"), mk(2, "Track 2"), mk(3, "track 1"))
    assert [t.id for t in c.sort(c.tracks, "title")] == [3, 2, 1]
    assert [t.id for t in c.sort(c.tracks, "title", desc=True)] == [1, 2, 3]


def test_sort_other_keys():
    c = cache(mk(1, "a", duration=30, year=2000, bpm=None), mk(2, "b", duration=10, year=1990, bpm=120.0),
              mk(3, "c", duration=20, year=None, bpm=90.0))
    assert [t.id for t in c.sort(c.tracks, "duration")] == [2, 3, 1]
    assert [t.id for t in c.sort(c.tracks, "year")] == [3, 2, 1]
    assert [t.id for t in c.sort(c.tracks, "bpm")] == [1, 3, 2]


def test_album_order_uses_disc_and_track():
    c = cache(mk(1, "x", album="A", track_number=2, disc_number=1), mk(2, "y", album="A", track_number=1, disc_number=2),
              mk(3, "z", album="A", track_number=1, disc_number=1), mk(4, "w", album="A"))
    assert [t.id for t in c.sort(c.tracks, "album_order")] == [3, 1, 4, 2]


def test_albums_grouping():
    c = cache(mk(1, "a", "X", "One", track_number=2, year=2001), mk(2, "b", "X", "one", track_number=1),
              mk(3, "c", "Y", "Mix"), mk(4, "d", "Z", "Mix"), mk(5, "e", "Q", ""))
    albums = c.albums()
    assert [a.name for a in albums] == ["Mix", "One", ""]          # no-album group last
    one = next(a for a in albums if a.name.lower() == "one")
    assert one.artist == "X" and one.year == 2001 and [t.id for t in one.tracks] == [2, 1]
    assert next(a for a in albums if a.name == "Mix").artist == "Various Artists"


def test_artists_grouping():
    c = cache(mk(1, "a", "Bee", "A1"), mk(2, "b", "bee", "A2"), mk(3, "c", "Ant", "A1"), mk(4, "d", ""))
    artists = c.artists()
    assert [a.name for a in artists] == ["Ant", "Bee", ""]
    assert artists[1].album_count == 2 and len(artists[1].tracks) == 2


def test_playlist_tracks_order_and_missing():
    c = cache(mk(1, "a"), mk(2, "b"), mk(3, "c"), playlists=[Playlist(1, "P", "", [3, 1, 99])])
    assert [t.id for t in c.playlist_tracks(c.playlists[0])] == [3, 1]


def test_reload_resets_derived_state():
    c = cache(mk(1, "alpha"))
    assert c.search("alpha") and c.albums()
    c.load(LibraryData(status=OK, tracks=[mk(2, "beta", album="B")]))
    assert c.search("alpha") == [] and [a.name for a in c.albums()] == ["B"]
