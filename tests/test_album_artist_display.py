from moum_player.library.cache import LibraryCache, album_display_artist, main_artist
from moum_player.library.models import OK, LibraryData, Track


def lib(album, artists, **kw):
    return [Track(id=i + 1, path=f"C:/m/{album}{i}.flac", title=f"t{i}", artist=a, album=album, **kw)
            for i, a in enumerate(artists)]


def artist_of(tracks, album=None):
    c = LibraryCache(LibraryData(status=OK, tracks=tracks))
    albums = c.albums()
    assert len(albums) == 1
    return albums[0].artist


def test_bangarang():
    ts = lib("Bangarang", ["Skrillex", "Skrillex feat. Sirah", "Skrillex & The Doors", "Skrillex & Wolfgang Gartner",
                           "Skrillex, 12th Planet & Kill the Noise", "Skrillex feat. Ellie Goulding"])
    assert artist_of(ts) == "Skrillex"


def test_full_name_with_ampersand_kept():
    ts = lib("Bookends", ["Simon & Garfunkel"] * 3 + ["Simon & Garfunkel feat. X"])
    assert artist_of(ts) == "Simon & Garfunkel"


def test_band_name_kept_when_half_have_guests():
    assert artist_of(lib("A", ["Earth, Wind & Fire"] * 3 + ["Earth, Wind & Fire feat. X"] * 3)) == "Earth, Wind & Fire"
    assert artist_of(lib("B", ["Simon & Garfunkel"] * 2 + ["Simon & Garfunkel feat. Y"] * 2)) == "Simon & Garfunkel"
    assert main_artist("宇多田ヒカル×椎名林檎") == "宇多田ヒカル"


def test_true_compilation_is_various():
    assert artist_of(lib("Hits", ["A", "B", "C", "D"])) == "Various Artists"


def test_tie_is_various():
    assert artist_of(lib("Split", ["A feat. B", "A", "C", "C & D"])) == "Various Artists"


def test_album_artist_wins():
    ts = lib("Comp", ["A", "B", "C"])
    ts[0].album_artist = "Label Mix"
    ts[1].album_artist = "Label Mix"
    ts[2].album_artist = "Other"
    assert artist_of(ts) == "Label Mix"


def test_japanese_separators():
    assert main_artist("宇多田ヒカル、椎名林檎") == "宇多田ヒカル"
    assert main_artist("A × B") == "A"
    assert main_artist("A（feat. B）") == "A"
    assert main_artist("A (feat. B)") == "A"
    assert main_artist("A ft B") == "A"
    assert main_artist("A X B") == "A"
    assert main_artist("A vs. B") == "A"
    assert main_artist("A with B") == "A"
    assert main_artist("A and B") == "A"
    ts = lib("Alb", ["宇多田ヒカル", "宇多田ヒカル、椎名林檎", "宇多田ヒカル × 誰か"])
    assert artist_of(ts) == "宇多田ヒカル"


def test_xylophone_not_split():
    assert main_artist("Max Roach") == "Max Roach"
    assert main_artist("Alex") == "Alex"


def test_grouping_one_album_and_no_override_written():
    ts = lib("Bangarang", ["Skrillex", "Skrillex feat. Sirah", "Skrillex & Doors"])
    c = LibraryCache(LibraryData(status=OK, tracks=ts))
    assert len(c.albums()) == 1
    # display only: tracks keep their real (empty) album artist
    assert all(t.album_artist == "" for t in ts)
    assert album_display_artist(ts) == "Skrillex"
