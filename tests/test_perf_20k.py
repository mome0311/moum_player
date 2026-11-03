"""Speed with a 20,000-track synthetic library (tmp DB). Timings are printed (run with -s) and asserted
against generous limits so a slow machine does not flake while a real regression still fails."""
import time

import pytest

from moum_player.library.cache import LibraryCache
from moum_player.library.deck_reader import read_library
from moum_player.library.models import OK
from synth import make_deck_db, random_tracks

N = 20_000


@pytest.fixture(scope="module")
def big(tmp_path_factory):
    d = tmp_path_factory.mktemp("big")
    p = d / "local_library.db"
    make_deck_db(p, random_tracks(N), [("Big", list(range(1, 5001)))])
    return p


def timed(fn, repeat=1):
    best = 1e9
    out = None
    for _ in range(repeat):
        t = time.perf_counter()
        out = fn()
        best = min(best, time.perf_counter() - t)
    return best, out


def test_read_cache_search_sort_group(big):
    t_read, data = timed(lambda: read_library(big))
    assert data.status == OK and len(data.tracks) == N
    cache = LibraryCache()
    t_load, _ = timed(lambda: cache.load(data))
    t_search_cold, r1 = timed(lambda: cache.search("blue"))
    t_search_inc, r2 = timed(lambda: cache.search("blue night"))
    t_search_multi, _ = timed(lambda: cache.search("neon glass 12"), repeat=3)
    t_sort_title, s1 = timed(lambda: cache.sort(cache.tracks, "title"))
    t_sort_album, _ = timed(lambda: cache.sort(cache.tracks, "album_order"))
    t_albums, albums = timed(cache.albums)
    t_artists, artists = timed(cache.artists)
    t_pl, pl = timed(lambda: cache.playlist_tracks(cache.playlists[0]))
    print(f"\n[20k tracks] read={t_read*1000:.0f}ms load(prep)={t_load*1000:.0f}ms "
          f"search cold={t_search_cold*1000:.1f}ms incremental={t_search_inc*1000:.1f}ms "
          f"multi={t_search_multi*1000:.1f}ms sort title={t_sort_title*1000:.0f}ms "
          f"album_order={t_sort_album*1000:.0f}ms albums={t_albums*1000:.0f}ms({len(albums)}) "
          f"artists={t_artists*1000:.0f}ms({len(artists)}) playlist(5000)={t_pl*1000:.1f}ms")
    assert len(r1) > 100 and len(r2) < len(r1)
    assert len(s1) == N
    assert t_read < 3.0
    assert t_load < 2.0
    assert t_search_cold < 0.15
    assert t_search_inc < 0.05
    assert t_search_multi < 0.15
    assert t_sort_title < 1.0 and t_sort_album < 1.5
    assert t_albums < 1.0 and t_artists < 1.0
    assert len(pl) == 5000


def test_sorted_output_is_ordered(big):
    cache = LibraryCache(read_library(big))
    durs = [t.duration for t in cache.sort(cache.tracks, "duration")]
    assert durs == sorted(durs)
