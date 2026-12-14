"""Merge artist names: grouping rules (case, full-width, spaces, "The ", feat. as a hint only), the
panel, overrides in player.db with Undo, optional tag writing of the player's own songs. moum deck's
database is never written. Offscreen Qt, tmp data only."""
from types import SimpleNamespace as NS

from moum_player.library import artist_variants as av
from moum_player.library.player_db import LibRow, path_key
from p2_helpers import make_song, sha
from synth import make_deck_db
from test_p2_ui import build


def T(artist, album_artist=""):
    return NS(artist=artist, album_artist=album_artist)


def test_norm_key_and_feat():
    assert av.norm_key("Ｐｏｒｔｅｒ　Ｒｏｂｉｎｓｏｎ") == av.norm_key("porter  robinson ") == "porter robinson"
    assert av.norm_key("The Beatles") == av.norm_key("beatles")
    assert av.split_feat("Porter Robinson feat. Totally Enormous") == ("Porter Robinson", "feat. Totally Enormous")
    assert av.split_feat("A (ft. B)") == ("A", "(ft. B)")
    assert av.split_feat("Feat Band") == ("Feat Band", "")


def test_find_groups_most_used_first_and_feat_is_a_hint():
    ts = [T("Porter Robinson")] * 3 + [T("porter robinson"), T("Ｐｏｒｔｅｒ　Ｒｏｂｉｎｓｏｎ"),
                                       T("Porter Robinson feat. X"), T("Solo"), T("Other", "Various Artists")]
    gs = av.find_groups(ts)
    assert len(gs) == 1
    g = gs[0]
    assert g.keep == "Porter Robinson" and g.spellings[0] == ("Porter Robinson", 3) and len(g.spellings) == 3
    assert g.feat == [("Porter Robinson feat. X", 1)]
    # a tie prefers the half-width, mixed-case spelling
    g2 = av.find_groups([T("ABC Band"), T("abc band")])[0]
    assert g2.keep == "ABC Band"
    ch = av.changes_for(ts + [T("x", "porter robinson")], {"porter robinson": "Porter Robinson"})
    assert [f for _t, f in ch] == [{"artist": "Porter Robinson"}, {"album_artist": "Porter Robinson"}]


def _setup(tmp_path, deck_db_path):
    known = tmp_path / "deck_music"
    tracks = []
    for i, artist in enumerate(("Neon Coast", "Neon Coast", "neon coast", "ＮＥＯＮ ＣＯＡＳＴ")):
        f = make_song(known / f"d{i}.flac", f"D{i}", artist, "Night", track=i + 1, value=0.05 + i / 50)
        tracks.append({"rel_path": str(f), "title": f"D{i}", "artist": artist, "album": "Night",
                       "duration_sec": 1.0, "track_number": i + 1, "file_format": "flac"})
    make_deck_db(deck_db_path, tracks)


def test_merge_panel_saves_overrides_undo_and_never_writes_deck(qtbot, tmp_path, deck_db_path):
    _setup(tmp_path, deck_db_path)
    win = build(qtbot)
    own = make_song(tmp_path / "own" / "o.flac", "Own", "neon  coast", "Night", track=5)
    win.pdb.add_library([LibRow(path=str(own), title="Own", artist="neon  coast", album="Night", track_number=5)])
    win._own_changed()
    deck_before = sha(deck_db_path)
    file_before = sha(own)
    win.open_merge_artists()
    win.wait_jobs()
    p = win.overlay.panel
    assert p is not None and len(p.rows) == 1 and p.rows[0].keep() == "Neon Coast"
    assert p.merge_btn.isEnabled() and p.write_tags.isEnabled()
    p.grab()
    assert p.write_tags.isChecked()                                                # default on (Settings)
    p.write_tags.setChecked(False)                                                 # this test: library only
    # pick another spelling, then back: the chips are exclusive
    p.rows[0].chips[1][1].click()
    assert p.rows[0].keep() == p.rows[0].group.spellings[1][0]
    p.rows[0].chips[0][1].click()
    p.request_apply()
    assert win.overlay is None
    assert {t.artist for t in win.cache.tracks} == {"Neon Coast"}
    assert sha(deck_db_path) == deck_before and sha(own) == file_before          # files / deck untouched
    stored = win.pdb.load_overrides()
    assert stored[path_key(str(own))].artist == "Neon Coast"
    win.toast.button("Undo").click()
    assert sorted({t.artist for t in win.cache.tracks}) == sorted({"Neon Coast", "neon coast", "ＮＥＯＮ ＣＯＡＳＴ",
                                                                   "neon  coast"})
    assert path_key(str(own)) not in win.pdb.load_overrides()


def test_merge_can_write_own_files_and_undo_writes_back(qtbot, tmp_path, deck_db_path):
    from moum_player.library.tag_writer import read_tags
    from moum_player.ui import tidy

    _setup(tmp_path, deck_db_path)
    win = build(qtbot)
    own = make_song(tmp_path / "own" / "o.flac", "Own", "neon coast", "Night", track=5)
    win.pdb.add_library([LibRow(path=str(own), title="Own", artist="neon coast", album="Night", track_number=5)])
    win._own_changed()
    deck_files = {p: sha(p) for p in (tmp_path / "deck_music").iterdir()}
    n = tidy.merge_artists(win, {"neon coast": "Neon Coast", "ＮＥＯＮ ＣＯＡＳＴ": "Neon Coast"}, write_tags=True)
    assert n == 3
    assert read_tags(own)["artist"] == "Neon Coast"
    assert any(sha(p) != deck_files[p] for p in deck_files)                        # deck's songs get tags too
    win.toast.button("Undo").click()
    assert read_tags(own)["artist"] == "neon coast"


def test_no_variants_shows_a_toast(qtbot, tmp_path, deck_db_path):
    make_deck_db(deck_db_path, [{"rel_path": str(tmp_path / "a.flac"), "title": "A", "artist": "Solo"}])
    win = build(qtbot)
    win.open_merge_artists()
    win.wait_jobs()
    assert win.overlay is None and win.toast.isVisible()
