"""Album page: a "Disc n" band above each disc of a multi-disc album (ui/song_list.disc_headers, TrackModel,
SongDelegate.sizeHint), the Japanese string, and the album sort / play order (disc, then track)."""
from PySide6.QtWidgets import QStyleOptionViewItem

from moum_player.library.models import OK, LibraryData, Track
from moum_player.library.cache import LibraryCache
from moum_player.ui import i18n
from moum_player.ui.song_list import HEAD_H, SongListView, TrackModel, disc_headers
from moum_player.ui.theme import px


def T(i, disc, track, album="A"):
    return Track(id=i, path=f"C:/m/{i}.flac", title=f"t{i}", artist="x", album=album, track_number=track, disc_number=disc)


def test_two_discs_get_a_header_at_each_discs_first_song():
    ts = [T(1, 1, 1), T(2, 1, 2), T(3, 2, 1), T(4, 2, 2)]
    assert disc_headers(ts) == {0: 1, 2: 2}


def test_one_disc_or_no_disc_numbers_has_no_header():
    assert disc_headers([T(1, 1, 1), T(2, 1, 2)]) == {}
    assert disc_headers([T(1, None, 1), T(2, None, 2)]) == {}
    assert disc_headers([T(1, 2, 1), T(2, 2, 2)]) == {}          # only disc 2 owned: still one disc
    assert disc_headers([]) == {}


def test_song_without_disc_number_stays_with_disc_1():
    ts = [T(1, None, 1), T(2, 1, 2), T(3, 2, 1)]
    assert disc_headers(ts) == {0: 1, 2: 2}


def test_album_sort_and_play_order_is_disc_then_track():
    tracks = [T(1, 2, 1), T(2, 1, 2), T(3, 2, 2), T(4, 1, 1), T(5, None, 3)]
    c = LibraryCache(LibraryData(status=OK, tracks=tracks))
    assert [t.id for t in c.album_by_key("a").tracks] == [4, 2, 5, 1, 3]
    assert [t.id for t in c.sort(list(c.tracks), "album", False)] == [4, 2, 5, 1, 3]


def test_model_only_in_album_mode_and_row_height(qtbot):
    ts = [T(1, 1, 1), T(2, 2, 1)]
    album, songs = SongListView(album_mode=True), SongListView()
    qtbot.addWidget(album)
    qtbot.addWidget(songs)
    album.tmodel.set_tracks(ts)
    songs.tmodel.set_tracks(ts)
    assert album.tmodel.disc_heads == {0: 1, 1: 2} and songs.tmodel.disc_heads == {}
    d = album.itemDelegate()
    opt = QStyleOptionViewItem()
    assert d.sizeHint(opt, album.tmodel.index(0)).height() == px(40) + px(HEAD_H)
    assert songs.itemDelegate().sizeHint(opt, songs.tmodel.index(0)).height() == px(40)
    album.tmodel.set_tracks([T(1, 1, 1), T(2, 1, 2)])
    assert d.sizeHint(opt, album.tmodel.index(0)).height() == px(40)


def test_disc_label_is_japanese():
    i18n.set_language("ja")
    try:
        assert i18n.tr("Disc {n}", n=2) == "ディスク2"
    finally:
        i18n.set_language("en")
