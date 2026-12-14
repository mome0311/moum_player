"""Find missing covers / Complete missing tags: candidates from iTunes and MusicBrainz (a FAKE fetcher -
no network in the test suite), the file-name parser, saving as player overrides, Undo, embedding into
own songs' files, offline handling. Offscreen Qt, tmp data only; moum deck's database is never written."""
import hashlib
import shutil

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QColor, QImage

from moum_player.library import artwork, cover_fetch, online_lookup, tag_suggest
from moum_player.library.models import Track
from moum_player.ui import online_tools
from p2_helpers import make_song
from test_p2_ui import build
from test_ui_sources import _lib
from platform_marks import windows_only


def png(color="#c04040", size=40) -> bytes:
    img = QImage(size, size, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


class FakeFetcher:
    """Answers like the services do; records every URL asked for."""

    def __init__(self, offline=False):
        self.offline = offline
        self.urls = []

    def get_json(self, url, params=None):
        self.urls.append((url, dict(params or {})))
        if self.offline:
            raise online_lookup.OfflineError("no network")
        if "itunes.apple.com" in url:
            return {"results": [
                {"collectionName": "Alb X", "artistName": "A1", "releaseDate": "2020-01-01T00:00:00Z",
                 "artworkUrl100": "https://is1.example/img/100x100bb.jpg"},
                {"collectionName": "Something Else", "artistName": "A1",
                 "artworkUrl100": "https://is1.example/other/100x100bb.jpg"}]}
        if "deezer.com" in url:
            return {"data": []}
        if "/release/" in url:
            return {"releases": [
                {"id": "r1", "score": 100, "title": "Alb X", "date": "2020", "release-group": {"id": "g1"},
                 "artist-credit": [{"name": "A1"}]},
                {"id": "r2", "score": 95, "title": "Alb X", "release-group": {"id": "g2"}}]}
        if "/recording/" in url:
            return {"recordings": [
                {"score": 100, "title": "Real Title", "length": 1000,
                 "artist-credit": [{"name": "A1"}],
                 "releases": [{"title": "Alb X", "date": "2019-05-01",
                               "release-group": {"primary-type": "Album"},
                               "media": [{"position": 1, "track-offset": 2}]}]}]}
        raise AssertionError(url)

    def get_bytes(self, url):
        self.urls.append((url, {}))
        if self.offline:
            raise online_lookup.OfflineError("no network")
        if "r2" in url:
            raise LookupError(url)                   # a release without a picture (CAA 404)
        return png("#3060c0" if "1000x1000" in url or "1200" in url else "#c04040")


@pytest.fixture
def fake(monkeypatch):
    f = FakeFetcher()
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    return f


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ---- library side -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path, want", [
    (r"D:\Music\Porter Robinson\Nurture\01 Lifelines.flac",
     {"track_no": 1, "title": "Lifelines", "album": "Nurture", "artist": "Porter Robinson"}),
    (r"D:\Music\Thomas Bangalter\Mythologies (2023)\Disc 2\01 Daphné.aiff",
     {"track_no": 1, "title": "Daphné", "disc": 2, "year": 2023, "album": "Mythologies",
      "artist": "Thomas Bangalter"}),
    (r"D:\Downloads\03 Neon Coast - Exit.mp3", {"track_no": 3, "artist": "Neon Coast", "title": "Exit"}),
    (r"D:\Music\Artist\[2019] Album\1-02 Song_Name.flac",
     {"disc": 1, "track_no": 2, "title": "Song Name", "year": 2019, "album": "Album", "artist": "Artist"}),
    (r"D:\dl\1.flac", {}),
])
def test_parse_path(path, want):
    assert tag_suggest.parse_path(path) == want


@windows_only
def test_weak_fields_and_file_name_suggestions():
    t = Track(id=1, path=r"D:\Music\Neon Coast\Night Drive\02 Tail Lights.flac", title="02 Tail Lights",
              artist="Neon Coast", album="Night Drive", year=2024, track_number=None)
    assert tag_suggest.weak_fields(t) == ["title", "track_no"]          # title = the file name
    s = tag_suggest.suggest_from_path(t)
    assert s.changes == {"title": ("02 Tail Lights", "Tail Lights", "file"), "track_no": (None, 2, "file")}
    full = Track(id=2, path="x.flac", title="T", artist="A", album="B", year=2000, track_number=1)
    assert tag_suggest.weak_fields(full) == [] and not tag_suggest.suggest_from_path(full).changes


def test_musicbrainz_lookup_fills_only_weak_fields():
    t = Track(id=1, path=r"C:\m\0.flac", title="Real Title", artist="A1", album="", duration=1.2)
    s = tag_suggest.suggest_online(t, FakeFetcher())
    assert s.changes == {"album": ("", "Alb X", "musicbrainz"), "year": (None, 2019, "musicbrainz"),
                         "track_no": (None, 3, "musicbrainz")}          # title / artist kept
    assert tag_suggest.form_for(s.changes) == {"album": "Alb X", "year": 2019, "track_no": 3}


def test_cover_candidates_itunes_then_musicbrainz():
    f = FakeFetcher()
    cands = cover_fetch.find_candidates("A1", "Alb X", f)
    assert [(c.source, c.title) for c in cands] == [("itunes", "Alb X"), ("musicbrainz", "Alb X"),
                                                    ("musicbrainz", "Alb X")]   # "Something Else" left out
    assert cands[0].full_url.endswith("/1000x1000bb.jpg") and cands[0].thumb_url.endswith("/200x200bb.jpg")
    kept = cover_fetch.fetch_thumbs(cands, f)
    assert len(kept) == 2 and all(c.thumb for c in kept)                  # r2 has no picture: dropped
    with pytest.raises(online_lookup.OfflineError):
        cover_fetch.find_candidates("A1", "Alb X", FakeFetcher(offline=True))


def test_user_agent_names_the_program_only():
    ua = online_lookup.USER_AGENT
    assert ua.startswith("moum-player/") and "@" not in ua
    assert online_lookup.mb_quote('AC/DC "live"') == '"AC\\/DC \\"live\\""'


def test_embed_and_remove_cover(tmp_path):
    f = make_song(tmp_path / "a.flac", "T", "A", "B")
    assert artwork.embedded_artwork(f) is None
    assert cover_fetch.embed_cover(f, png())
    assert artwork.embedded_artwork(f) == png()
    assert cover_fetch.remove_cover(f) and artwork.embedded_artwork(f) is None


# ---- UI -------------------------------------------------------------------------------------------------------
def test_find_cover_for_an_album_saves_it_in_player_db_with_undo(qtbot, tmp_path, deck_db_path, fake):
    _lib(tmp_path, deck_db_path)
    before = sha(deck_db_path)
    win = build(qtbot)
    a = next(a for a in win.cache.albums() if a.name == "Alb X")
    from moum_player.library.cache import album_key

    k = album_key(a.tracks[0])
    panel = win.open_find_covers([k])                     # the album menu: looks up straight away
    online_tools.wait(win)
    row = panel.rows[0]
    assert len(row.thumbs) == 2 and row.thumbs[0].isChecked() and panel.save_btn.isEnabled()
    panel.save_btn.click()
    online_tools.wait(win)
    assert win.overlay is None
    ts = win.cache.album_by_key(k).tracks
    arts = {win.cache.art_path(t) for t in ts}
    assert len(arts) == 1 and arts.pop().endswith(".png")               # the picture stored by moum player
    assert all(win._ov[win._key(t)].artwork_id for t in ts)
    assert QImage(win.cache.art_path(ts[0])).pixelColor(1, 1).name() == "#3060c0"   # the big picture
    assert sha(deck_db_path) == before                                   # deck's DB never written
    assert any("itunes.apple.com" in u for u, _p in fake.urls)


def test_cover_undo_restores(qtbot, tmp_path, deck_db_path, fake, monkeypatch):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    from moum_player.library.cache import album_key

    a = next(a for a in win.cache.albums() if a.name == "Alb X")
    k = album_key(a.tracks[0])
    toasts = []
    real = win.show_toast
    monkeypatch.setattr(win, "show_toast", lambda text, *a, **kw: (toasts.append((text, kw)), real(text, *a, **kw)))
    need = online_tools._needs_for_keys(win, [k])[0]
    assert online_tools.apply_covers(win, [(need, png())]) >= 1
    assert all(win._ov[win._key(t)].artwork_id for t in win.cache.album_by_key(k).tracks)
    undo = toasts[-1][1]["actions"][0][1]
    undo()
    assert not any(win._key(t) in win._ov for t in win.cache.album_by_key(k).tracks)


def test_scan_lists_albums_without_cover_and_no_network_until_asked(qtbot, tmp_path, deck_db_path, fake):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    win.open_find_covers()
    online_tools.wait(win)
    panel = win.overlay.panel
    assert sorted(n.name for n in panel.needs) == ["Alb X", "Alb Y", "Alb Z"]
    assert fake.urls == []                                                # nothing asked online yet
    panel.bar.btn.click()
    online_tools.wait(win)
    found = {r.need.name: len(r.thumbs) for r in panel.rows}
    assert found == {"Alb X": 2, "Alb Y": 0, "Alb Z": 0} and not panel.busy()   # other titles are not offered
    assert panel.save_btn.text() == "Save 1"


def test_offline_shows_a_message(qtbot, tmp_path, deck_db_path, monkeypatch):
    _lib(tmp_path, deck_db_path)
    off = FakeFetcher(offline=True)
    monkeypatch.setattr(online_tools, "FETCHER", lambda: off)
    win = build(qtbot)
    win.open_find_covers()
    online_tools.wait(win)
    panel = win.overlay.panel
    panel.bar.btn.click()
    online_tools.wait(win)
    assert not panel.busy() and "connection" in panel.bar.status.text().lower() or "接続" in panel.bar.status.text()
    assert not panel.save_btn.isEnabled()


def test_online_lookups_can_be_turned_off(qtbot, tmp_path, deck_db_path, fake):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    win.set_setting("online_lookup", False)
    from moum_player.library.cache import album_key

    k = album_key(win.cache.albums()[0].tracks[0])
    panel = win.open_find_covers([k])
    online_tools.wait(win)
    assert not panel.bar.btn.isEnabled() and fake.urls == []


def test_complete_tags_saves_overrides_and_writes_own_files_when_ticked(qtbot, tmp_path, deck_db_path, fake):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    t = next(t for t in win.cache.tracks if t.title == "T0")
    win.open_complete_tags([t])
    win.wait_jobs()
    panel = win.overlay.panel
    assert panel is not None and len(panel.rows) == 1
    panel.bar.btn.click()                                                 # MusicBrainz (fake)
    online_tools.wait(win)
    row = panel.rows[0]
    assert set(row.checks) >= {"year"} and panel.save_btn.isEnabled()
    row.checks["year"][0].setChecked(True)
    picks = panel.picks()
    panel.save_btn.click()
    online_tools.wait(win)
    assert win.overlay is None
    t2 = win.cache.by_id[t.id]
    assert t2.year == 2019 and win._ov[win._key(t2)].year == 2019
    assert picks and picks[0][1]["year"] == 2019


def test_complete_tags_undo_and_own_file_write(qtbot, tmp_path, deck_db_path, monkeypatch):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    own_src = make_song(tmp_path / "own" / "Some Artist" / "Some Album" / "04 Own Song.flac")   # no tags at all
    t = Track(id=99, path=str(own_src), title="04 Own Song", own=True)
    toasts = []
    real = win.show_toast
    monkeypatch.setattr(win, "show_toast", lambda text, *a, **kw: (toasts.append((text, kw)), real(text, *a, **kw)))
    monkeypatch.setattr(win, "_reapply", lambda tracks: None)
    s = tag_suggest.suggest_from_path(t)
    assert tag_suggest.form_for(s.changes) == {"title": "Own Song", "artist": "Some Artist", "album": "Some Album",
                                               "track_no": 4}
    assert online_tools.apply_tags(win, [(t, tag_suggest.form_for(s.changes))], write_tags=True) == 1
    from moum_player.library.tag_writer import read_tags

    tags = read_tags(own_src)
    assert tags.get("title") == "Own Song" and tags.get("album") == "Some Album"
    toasts[-1][1]["actions"][0][1]()                                      # Undo
    assert win._key(t) not in win._ov and not read_tags(own_src).get("album")


def test_deck_songs_files_are_written_but_never_the_deck_db(qtbot, tmp_path, deck_db_path, monkeypatch):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    monkeypatch.setattr(win, "_reapply", lambda tracks: None)
    src = make_song(tmp_path / "deck" / "A" / "B" / "05 Deck Song.flac")
    t = Track(id=98, path=str(src), title="05 Deck Song", own=False)
    deck_before = sha(deck_db_path)
    assert online_tools.apply_tags(win, [(t, {"title": "Deck Song", "track_no": 5})], write_tags=True) == 1
    from moum_player.library.tag_writer import read_tags

    assert read_tags(src)["title"] == "Deck Song" and read_tags(src)["track_no"] == "5"   # the file gets the tags
    assert sha(deck_db_path) == deck_before                               # moum deck's database: never


# ---- barcode, Deezer and "find a better cover" (BC) --------------------------------------------------------------------
BARCODE = "4943674402915"


class StoreFake(FakeFetcher):
    """FakeFetcher whose iTunes answers every album of the library, plus the iTunes lookup (UPC) and Deezer."""

    def __init__(self, upc_rows=None, deezer_rows=None, deezer_upc=None):
        super().__init__()
        self.upc_rows = upc_rows or []              # [(collectionName, picture name)]
        self.deezer_rows = deezer_rows or []        # [(title, artist, picture name)]
        self.deezer_upc = deezer_upc                # (title, artist, picture name) | None

    @staticmethod
    def _dz(title, artist, pic):
        return {"id": 7, "title": title, "artist": {"name": artist}, "release_date": "2024-01-01",
                "cover_medium": f"https://cdn-images.dzcdn.net/images/cover/{pic}/250x250-000000-80-0-0.jpg",
                "cover_xl": f"https://cdn-images.dzcdn.net/images/cover/{pic}/1000x1000-000000-80-0-0.jpg"}

    def get_json(self, url, params=None):
        if "itunes.apple.com/lookup" in url:
            self.urls.append((url, dict(params or {})))
            return {"results": [{"wrapperType": "collection", "collectionName": n, "artistName": "A1",
                                 "artworkUrl100": f"https://is1.example/{p}/100x100bb.jpg"} for n, p in self.upc_rows]}
        if "itunes.apple.com/search" in url:
            self.urls.append((url, dict(params or {})))
            return {"results": [
                {"collectionName": n, "artistName": "A1", "artworkUrl100": f"https://is1.example/{n[-1].lower()}/100x100bb.jpg"}
                for n in ("Alb X", "Alb Y", "Alb Z")]}
        if "api.deezer.com/album/upc:" in url:
            self.urls.append((url, {}))
            if self.deezer_upc is None:
                return {"error": {"type": "DataException", "message": "no data", "code": 800}}
            return self._dz(*self.deezer_upc)
        if "api.deezer.com/search/album" in url:
            self.urls.append((url, dict(params or {})))
            return {"data": [self._dz(*r) for r in self.deezer_rows]}
        return super().get_json(url, params)

    def get_bytes(self, url):
        if "/upc/" in url:
            self.urls.append((url, {}))
            return png("#ff66b4")                                  # an exact (barcode) match
        if "dzcdn.net" in url:
            self.urls.append((url, {}))
            return png("#7800c8" if "1000x1000" in url else "#c800c8")
        return super().get_bytes(url)


def _tag_barcode(path, value=BARCODE, key="BARCODE"):
    from mutagen.flac import FLAC

    f = FLAC(str(path))
    f[key] = value
    f.save()


def test_barcode_is_read_from_the_tags_and_cleaned(tmp_path):
    f = make_song(tmp_path / "a.flac", "T", "A", "Alb")
    assert cover_fetch.read_barcode(f) == ""
    _tag_barcode(f, " 4943-6744-02915 ")
    assert cover_fetch.read_barcode(f) == BARCODE
    g = make_song(tmp_path / "b.flac", "T", "A", "Alb")
    _tag_barcode(g, "012345678905", "UPC")
    assert cover_fetch.read_barcode(g) == "012345678905"
    h = make_song(tmp_path / "c.flac", "T", "A", "Alb")
    _tag_barcode(h, "not a barcode")
    assert cover_fetch.read_barcode(h) == "" and cover_fetch.read_barcode(tmp_path / "missing.flac") == ""
    from mutagen import id3
    from mutagen.aiff import AIFF

    w = make_song(tmp_path / "d.aiff", "T", "A", "Alb")
    a = AIFF(str(w))
    a.tags.add(id3.TXXX(encoding=3, desc="BARCODE", text=[BARCODE]))
    a.save()
    assert cover_fetch.read_barcode(w) == BARCODE


def test_find_candidates_ranks_barcode_matches_then_text_matches_with_deezer_in_the_find_feature():
    f = StoreFake(upc_rows=[("Alb X", "upc")], deezer_upc=("Alb X", "A1", "dzupc"),
                  deezer_rows=[("Alb X", "A1", "dzupc"), ("Alb X (Deluxe)", "A1", "dztext"), ("Alb X", "Zed", "other")])
    cands = cover_fetch.find_candidates("A1", "Alb X", f, barcode=BARCODE)
    assert [(c.source, c.kind) for c in cands] == [("itunes", "itunes_upc"), ("deezer", "deezer_upc"),
                                                   ("itunes", "itunes"), ("deezer", "deezer"),
                                                   ("musicbrainz", "release"), ("musicbrainz", "release")]
    assert cands[1].full_url.endswith("1000x1000-000000-80-0-0.jpg")                  # the big Deezer picture
    asked = [u for u, _p in f.urls]
    assert any(u.endswith("itunes.apple.com/lookup") for u in asked) and any("upc:" in u for u in asked)
    # no barcode: nothing is looked up by barcode
    g = StoreFake(deezer_rows=[("Alb X", "A1", "dztext")])
    cands = cover_fetch.find_candidates("A1", "Alb X", g)
    assert [c.kind for c in cands][:2] == ["itunes", "deezer"]
    assert not any("/lookup" in u or "upc:" in u for u, _p in g.urls)
    assert len(cover_fetch.fetch_thumbs(cands, g)) == 3                               # r2 has no picture


def _lib_with_covered_album(tmp_path, deck_db_path):
    """The usual library, but Alb Y (file 2) has its own embedded picture."""
    _lib(tmp_path, deck_db_path)
    y = tmp_path / "m" / "2.flac"
    assert cover_fetch.embed_cover(y, png("#808080"))
    return y


def test_albums_for_covers_lists_the_covered_ones_only_when_asked(tmp_path, deck_db_path):
    y = _lib_with_covered_album(tmp_path, deck_db_path)
    assert y.exists() and cover_fetch.cover_source([str(y)]) == str(y)
    from types import SimpleNamespace

    def album(name, *paths, art=""):
        return SimpleNamespace(name=name, artist="A", tracks=[
            Track(id=i, path=p, title="t", artist="A", album=name, art_file=art) for i, p in enumerate(paths)])

    albums = [album("Alb X", str(tmp_path / "m" / "0.flac")), album("Alb Y", str(y)),
              album("Alb Z", str(tmp_path / "m" / "3.flac")), album("Own", str(tmp_path / "m" / "0.flac"), art="/x/a.png")]
    bare = cover_fetch.albums_for_covers(albums)
    assert [n.name for n in bare] == ["Alb X", "Alb Z"] and all(not n.has_cover for n in bare)
    every = cover_fetch.albums_for_covers(albums, include_covered=True)
    assert [(n.name, n.has_cover) for n in every] == [("Alb X", False), ("Alb Y", True), ("Alb Z", False), ("Own", True)]
    assert every[1].art_path == str(y) and every[3].art_path == "/x/a.png"
    assert [n.name for n in cover_fetch.albums_without_cover(albums)] == ["Alb X", "Alb Z"]


def test_find_covers_panel_can_include_albums_that_have_a_cover_and_replace_it_with_undo(
        qtbot, tmp_path, deck_db_path, monkeypatch):
    y = _lib_with_covered_album(tmp_path, deck_db_path)
    f = StoreFake()
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    before = sha(deck_db_path)
    win = build(qtbot)
    win.open_find_covers()
    online_tools.wait(win)
    panel = win.overlay.panel
    assert sorted(n.name for n in panel.needs) == ["Alb X", "Alb Z"]               # as before: no cover only
    assert panel.include.isVisible() and not panel.include.isChecked()
    assert panel.heading.lines()[1] == "2 albums without a cover"
    panel.include.setChecked(True)
    assert sorted(n.name for n in panel.needs) == ["Alb X", "Alb Y", "Alb Z"]
    assert panel.heading.lines()[1] == "3 albums"
    row_y = next(r for r in panel.rows if r.need.name == "Alb Y")
    assert row_y.need.has_cover and row_y.art.toolTip() == "Current cover"
    assert row_y.art.width() > next(r for r in panel.rows if r.need.name == "Alb X").art.width()   # big enough to compare
    panel.embed.setChecked(True)
    panel.bar.btn.click()
    online_tools.wait(win)
    row_x = next(r for r in panel.rows if r.need.name == "Alb X")
    assert len(row_x.thumbs) >= 1 and len(row_y.thumbs) >= 1
    assert row_x.choice() is not None                                               # no cover: the best match is picked
    assert row_y.choice() is None and row_y.skip.isChecked()                        # has a cover: kept unless chosen
    assert {n.name for n, _c in panel.picks()} == {"Alb X", "Alb Z"}               # Alb Y is only listed
    row_y.thumbs[0].setChecked(True)
    assert {n.name for n, _c in panel.picks()} == {"Alb X", "Alb Y", "Alb Z"}
    # the tick goes off and on again: looked-up candidates stay with their album
    panel.include.setChecked(False)
    assert sorted(n.name for n in panel.needs) == ["Alb X", "Alb Z"]
    panel.include.setChecked(True)
    row_y = next(r for r in panel.rows if r.need.name == "Alb Y")
    assert len(row_y.thumbs) >= 1 and row_y.thumbs[0].isChecked()                  # the choice survived
    assert artwork.embedded_artwork(y) is not None
    old_embedded = artwork.embedded_artwork(y)
    toasts = []
    real = win.show_toast
    monkeypatch.setattr(win, "show_toast", lambda text, *a, **kw: (toasts.append((text, kw)), real(text, *a, **kw)))
    panel.save_btn.click()
    online_tools.wait(win)
    assert win.overlay is None
    ys = win.cache.album_by_key(row_y.need.key).tracks
    assert all(win._ov[win._key(t)].artwork_id for t in ys)                         # replaced in player.db
    new_art = win.cache.art_path(ys[0])
    assert new_art.endswith(".png") and QImage(new_art).pixelColor(1, 1).name() == "#3060c0"
    assert artwork.embedded_artwork(y) != old_embedded                              # and in the file (embed ticked)
    assert QImage.fromData(artwork.embedded_artwork(y)).pixelColor(1, 1).name() == "#3060c0"
    assert sha(deck_db_path) == before                                              # deck's DB never written
    # Undo puts everything back: the override, and the file's own picture
    undo = next(kw["actions"][0][1] for _t, kw in reversed(toasts) if kw.get("actions"))
    undo()
    online_tools.wait(win)
    assert not any(win._key(t) in win._ov for t in win.cache.album_by_key(row_y.need.key).tracks)
    assert QImage.fromData(artwork.embedded_artwork(y)).pixelColor(1, 1).name() == QImage.fromData(old_embedded).pixelColor(1, 1).name()


def test_find_a_better_cover_for_one_album_shows_the_current_cover_and_keeps_it_by_default(
        qtbot, tmp_path, deck_db_path, monkeypatch):
    _lib_with_covered_album(tmp_path, deck_db_path)
    f = StoreFake()
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    win = build(qtbot)
    from moum_player.library.cache import album_key

    ay = next(a for a in win.cache.albums() if a.name == "Alb Y")
    panel = win.open_find_covers([album_key(ay.tracks[0])])        # the album menu: looks up straight away
    online_tools.wait(win)
    assert not panel.include.isVisible() and [n.name for n in panel.needs] == ["Alb Y"]
    row = panel.rows[0]
    assert row.need.has_cover and row.art.toolTip() == "Current cover" and row.thumbs
    assert row.choice() is None and not panel.save_btn.isEnabled()                  # nothing is replaced unless chosen
    row.thumbs[0].setChecked(True)
    assert panel.save_btn.isEnabled()


def test_barcode_tag_of_the_files_is_used_when_looking_up(qtbot, tmp_path, deck_db_path, monkeypatch):
    _lib(tmp_path, deck_db_path)
    _tag_barcode(tmp_path / "m" / "0.flac", BARCODE)
    f = StoreFake(upc_rows=[("Alb X", "upc")], deezer_upc=("Alb X", "A1", "dzupc"))
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    win = build(qtbot)
    win.open_find_covers()
    online_tools.wait(win)
    panel = win.overlay.panel
    panel.bar.btn.click()
    online_tools.wait(win)
    row_x = next(r for r in panel.rows if r.need.name == "Alb X")
    assert row_x.need.barcode == BARCODE
    assert [t.cand.kind for t in row_x.thumbs][:2] == ["itunes_upc", "deezer_upc"]
    assert row_x.thumbs[0].isChecked()
    row_z = next(r for r in panel.rows if r.need.name == "Alb Z")
    assert row_z.need.barcode == "" and all(t.cand.kind not in ("itunes_upc", "deezer_upc") for t in row_z.thumbs)
    assert any(p.get("upc") == BARCODE for u, p in f.urls if u.endswith("/lookup"))
    assert sum(1 for u, _p in f.urls if "upc:" in u) == 1                          # Deezer asked for Alb X only


def test_deezer_shows_up_as_a_source_and_in_japanese_the_texts_are_translated():
    from moum_player.ui import i18n
    from moum_player.ui.online_panels import _Thumb

    c = cover_fetch.CoverCandidate("deezer", "https://x/1000x1000.jpg", "https://x/250x250.jpg", "Alb", "A1", "2024")
    c.thumb = png()
    t = _Thumb(c)
    assert t.toolTip().startswith("Deezer · ") and t.accessibleName().startswith("Deezer ")
    i18n.set_language("ja")
    try:
        for s in ("Current cover", "another edition", "Include albums that already have a cover"):
            assert i18n.tr(s) != s
        assert i18n.tr("Include albums that already have a cover") == "ジャケットがあるアルバムも含める"
        assert i18n.tr("another edition") == "別の版"
    finally:
        i18n.set_language("en")


def test_album_menu_has_one_neutral_cover_label_and_reads_no_file(qtbot, tmp_path, deck_db_path, monkeypatch):
    from PySide6.QtCore import QPoint

    from moum_player.library import artwork
    from moum_player.library.cache import album_key

    _lib_with_covered_album(tmp_path, deck_db_path)
    win = build(qtbot)

    def boom(*_a, **_k):
        raise AssertionError("the album menu must not read files")

    monkeypatch.setattr(artwork, "find_artwork", boom)
    monkeypatch.setattr(artwork, "embedded_artwork", boom)
    monkeypatch.setattr(artwork, "folder_image", boom)

    def items(name):
        a = next(a for a in win.cache.albums() if a.name == name)
        win._album_menu_for(album_key(a.tracks[0]), QPoint(40, 40))
        texts = [x.text() for x in win._open_popup.actions() if not x.isSeparator()]
        win._open_popup.close()
        return texts

    for name in ("Alb Y", "Alb X"):                                    # with and without a cover: the same label
        got = items(name)
        assert "Find cover online…" in got and "Find a better cover…" not in got


def test_closing_the_window_resets_the_cover_cache_even_when_an_earlier_step_fails(qtbot, tmp_path, deck_db_path,
                                                                                   monkeypatch):
    from PySide6.QtGui import QCloseEvent

    from moum_player.ui import artwork_cache

    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    seen = []
    real_reset = artwork_cache.reset
    monkeypatch.setattr(artwork_cache, "reset", lambda: (seen.append(1), real_reset()))

    def boom():
        raise RuntimeError("settings window failed to close")

    monkeypatch.setattr(win, "close_settings_window", boom)
    with pytest.raises(RuntimeError):
        win.closeEvent(QCloseEvent())
    assert seen == [1]
    monkeypatch.undo()


def test_toggling_include_keeps_the_choices_and_a_second_look_up_skips_albums_already_looked_up(
        qtbot, tmp_path, deck_db_path, monkeypatch):
    _lib_with_covered_album(tmp_path, deck_db_path)
    f = StoreFake(deezer_rows=[("Alb X", "A1", "dzx"), ("Alb Y", "B2", "dzy")])
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    win = build(qtbot)
    win.open_find_covers()
    online_tools.wait(win)
    panel = win.overlay.panel
    panel.include.setChecked(True)
    panel.bar.btn.click()
    online_tools.wait(win)
    row_x = next(r for r in panel.rows if r.need.name == "Alb X")
    row_y = next(r for r in panel.rows if r.need.name == "Alb Y")
    assert len(row_y.thumbs) >= 2 and "Keep the current cover." in row_y.skip.toolTip()
    assert "without a cover" in row_x.skip.toolTip()
    row_x.thumbs[1].setChecked(True)
    row_y.thumbs[1].setChecked(True)
    panel.include.setChecked(False)
    panel.include.setChecked(True)
    row_x = next(r for r in panel.rows if r.need.name == "Alb X")
    row_y = next(r for r in panel.rows if r.need.name == "Alb Y")
    assert row_x.thumbs[1].isChecked() and row_y.thumbs[1].isChecked()
    row_y.skip.setChecked(True)
    panel.include.setChecked(False)
    panel.include.setChecked(True)
    assert next(r for r in panel.rows if r.need.name == "Alb Y").skip.isChecked()
    n = len(f.urls)
    panel.bar.btn.click()
    online_tools.wait(win)
    assert len(f.urls) == n                                          # every album already had its answer
