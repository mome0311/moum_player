"""Disc number / total in Edit properties (player.db v9 overrides, tag writer, Undo), "2 discs" in the album hero,
telling lookup candidates apart (and never proposing the barcode as the catalog number), cover sizes and the
"clearly better" pre-pick. tmp data only; fake services, no network."""
from __future__ import annotations

import sqlite3

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QColor, QImage

from moum_player.library import album_lookup as al
from moum_player.library import cache, cd_meta, cover_fetch, overrides
from moum_player.library import tag_writer as tw
from moum_player.library.cover_fetch import CoverCandidate
from moum_player.library.models import OK, LibraryData, Track
from moum_player.library.player_db import SCHEMA_VERSION, Override, PlayerDB
from moum_player.ui import i18n
from test_album_lookup import MbFake, ctx_for, local_tracks, release
from test_tag_undo import _undo
from test_ui_u2 import build, lib, track  # noqa: F401


def png_bytes(w, h):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("#336699"))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


@pytest.fixture
def ja():
    i18n.set_language("ja")
    yield
    i18n.set_language("en")


# ---- player.db v9 -------------------------------------------------------------------------------------------------
def test_schema_is_9_and_a_v8_file_migrates_keeping_its_rows(tmp_path):
    p = tmp_path / "player.db"
    db = PlayerDB(p)
    db.save_overrides([Override(path="C:/m/a.flac", title="X", disc_number=2, disc_total=3)])
    db.conn.close()
    c = sqlite3.connect(p)
    c.execute("ALTER TABLE tracks DROP COLUMN disc_number")
    c.execute("ALTER TABLE tracks DROP COLUMN disc_total")
    c.execute("PRAGMA user_version=8")
    c.commit()
    c.close()
    db2 = PlayerDB(p)
    assert db2.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 10 and db2.writable
    row = next(iter(db2.load_overrides().values()))
    assert row.title == "X" and row.disc_number is None                 # the dropped data is gone, the rest is intact
    db2.save_overrides([Override(path="C:/m/a.flac", title="X", disc_number=2, disc_total=3)])
    got = next(iter(db2.load_overrides().values()))
    assert (got.title, got.disc_number, got.disc_total) == ("X", 2, 3)
    db2.conn.close()
    c = sqlite3.connect(p)                                               # half-migrated (columns there, v8): no error
    c.execute("PRAGMA user_version=8")
    c.commit()
    c.close()
    assert PlayerDB(p).writable


def test_a_row_with_only_a_disc_is_not_empty_and_an_empty_one_is_deleted(tmp_path):
    db = PlayerDB(tmp_path / "player.db")
    db.save_overrides([Override(path="C:/m/a.flac", disc_number=2)])
    assert len(db.load_overrides()) == 1
    db.save_overrides([Override(path="C:/m/a.flac")])
    assert db.load_overrides() == {}


# ---- overrides -------------------------------------------------------------------------------------------------------
def T(i, disc=None, album="A"):
    return Track(id=i, path=f"C:/m/{i}.flac", title=f"t{i}", artist="x", album=album, track_number=i, disc_number=disc)


def test_override_for_disc_number_total_and_back_to_deck():
    t = T(1, disc=1)
    o = overrides.override_for(t, None, {"disc_no": 2, "disc_total": 2})
    assert (o.disc_number, o.disc_total) == (2, 2)
    overrides.apply_one(t, o)
    assert (t.disc_number, t.disc_total) == (2, 2) and overrides.deck_values(t)["disc_number"] == 1
    o2 = overrides.override_for(t, o, {"disc_no": 1})                    # deck's value again: "not set"
    assert o2.disc_number is None
    o3 = overrides.override_for(t, o, {"disc_no": None})                 # emptied on purpose
    overrides.apply_one(t, o3)
    assert o3.disc_number == 0 and t.disc_number is None
    overrides.apply_one(t, None)
    assert (t.disc_number, t.disc_total) == (1, 0)


def test_album_disc_sections_and_sort_use_the_overridden_disc_number():
    ts = [T(1, 1), T(2, 1), T(3, 1), T(4, 1)]
    ov = {}
    for t in ts[2:]:
        ov[t.path] = overrides.override_for(t, None, {"disc_no": 2})
        overrides.apply_one(t, ov[t.path])
    c = cache.LibraryCache(LibraryData(status=OK, tracks=ts))
    from moum_player.ui.song_list import disc_headers

    a = c.album_by_key("a")
    assert [t.disc_number for t in a.tracks] == [1, 1, 2, 2] and disc_headers(a.tracks) == {0: 1, 2: 2}
    t1 = ts[0]
    overrides.apply_one(t1, overrides.override_for(t1, None, {"disc_no": 3}))
    c.update(list(ts), [t1])
    assert [t.id for t in c.album_by_key("a").tracks] == [2, 3, 4, 1]


# ---- Edit properties ---------------------------------------------------------------------------------------------------
def test_edit_track_disc_fields_save_write_file_and_undo(qtbot, lib):  # noqa: F811
    win = build(qtbot)
    t = track(win, "Song 1")
    win.edit_track(t)
    p = win.overlay.panel
    assert p.fields["disc_no"].text() == "" and p.fields["disc_total"].text() == ""
    p.fields["disc_no"].setText("2")
    p.fields["disc_total"].setText("2")
    p.tags.setChecked(True)
    p.save_btn.click()
    win.wait_jobs()
    assert (t.disc_number, t.disc_total) == (2, 2)
    ov = win.pdb.load_overrides()[win._key(t)]
    assert (ov.disc_number, ov.disc_total) == (2, 2)
    v = tw.read_values(t.path)
    assert (v["disc_no"], v["disc_total"]) == (2, 2)
    win.edit_track(t)                                                  # shown again (the total from the player)
    assert win.overlay.panel.fields["disc_no"].text() == "2" and win.overlay.panel.fields["disc_total"].text() == "2"
    win.close_overlay()
    _undo(win)                                                         # Edit > Undo tag writes
    assert tw.read_values(t.path)["disc_no"] == 0
    assert t.disc_number is None
    assert win.pdb.load_overrides().get(win._key(t)) is None or win.pdb.load_overrides()[win._key(t)].disc_number is None


def test_edit_track_disc_number_rejects_text_and_the_total_alone_is_kept(qtbot, lib):  # noqa: F811
    win = build(qtbot)
    t = track(win, "Song 2")
    win.edit_track(t)
    p = win.overlay.panel
    p.fields["disc_no"].setText("x")
    p.save_btn.click()
    assert win.overlay is not None and p.fields["disc_no"].property("invalid") is True
    p.fields["disc_no"].setText("")
    p.fields["disc_total"].setText("2")
    p.tags.setChecked(False)
    p.save_btn.click()
    assert t.disc_total == 2 and t.disc_number is None


def test_edit_several_songs_disc_mixed_and_only_what_was_changed(qtbot, lib):  # noqa: F811
    win = build(qtbot)
    a, b = track(win, "Song 0"), track(win, "Song 1")
    ov = overrides.override_for(a, None, {"disc_no": 2})
    win.pdb.save_overrides([ov])
    win._ov[win._key(a)] = ov
    win._reapply([a])
    win._edit = None
    win.edit_multi([a, b])
    p = win.overlay.panel
    assert p.fields["disc_no"].text() == "" and p.fields["disc_no"].placeholderText() == "Mixed"
    p.fields["disc_no"].setText("3")
    p.tags.setChecked(False)
    p.save_btn.click()
    assert (a.disc_number, b.disc_number) == (3, 3)
    win.edit_multi([a, b])
    assert win.overlay.panel.fields["disc_no"].text() == "3"


def test_cd_import_discs_become_overrides_when_not_a_single_first_disc(qtbot, lib):  # noqa: F811
    win = build(qtbot)
    t = track(win, "Song 1")
    t2 = track(win, "Song 2")
    win.store_import_rows([], {}, {t.path: (2, 2), t2.path: (1, 1)})
    got = win.pdb.load_overrides()
    assert (got[win._key(t)].disc_number, got[win._key(t)].disc_total) == (2, 2)
    assert win._key(t2) not in got


# ---- the album hero -----------------------------------------------------------------------------------------------------
def test_album_hero_says_how_many_discs(qtbot, lib, ja):  # noqa: F811
    win = build(qtbot)
    a = win.cache.album_by_key("first album")
    win._fill_hero(a)
    assert "枚組" not in win.page.album.hero.meta.text()
    for t, d in zip(a.tracks, (1, 2, 2)):
        o = overrides.override_for(t, None, {"disc_no": d})
        win.pdb.save_overrides([o])
        win._ov[win._key(t)] = o
    win._reapply(a.tracks)
    win._fill_hero(win.cache.album_by_key("first album"))
    assert "2枚組 · 3曲" in win.page.album.hero.meta.text()
    i18n.set_language("en")
    win._fill_hero(win.cache.album_by_key("first album"))
    assert "2 discs · 3 songs" in win.page.album.hero.meta.text()


def test_new_strings_have_japanese(ja):
    for text in ("Disc", "Disc #", "Total", "Total discs", "Higher quality"):
        assert i18n.tr(text) != text
    assert i18n.trn("{n} disc", "{n} discs", 2) == "2枚組"
    assert i18n.trn("{counts} track", "{counts} tracks", 34, counts="16+18") == "16+18曲"
    assert i18n.trn("+{n} identical edition", "+{n} identical editions", 1) == "同一のエディション +1件"
    assert i18n.tr("~{size}", size="1000×1000") == "約1000×1000"
    assert "{" not in i18n.tr("Total discs")


# ---- the album lookup keeps the disc ---------------------------------------------------------------------------------
def two_disc_release(mbid="two", **kw):
    r = release(mbid, n=4, **kw)
    trs = r["media"][0]["tracks"]
    r["media"] = [{"position": 1, "format": "Digital Media", "tracks": trs[:2]},
                  {"position": 2, "format": "Digital Media", "tracks": [dict(t, position=i + 1)
                                                                        for i, t in enumerate(trs[2:])]}]
    return r


def test_lookup_plan_stores_disc_in_the_override_form_too():
    rel = cd_meta.parse_full_release(two_disc_release())
    tracks = local_tracks()
    tracks[2].disc_number, tracks[2].track_number = 2, 1             # the files say disc 2, track 1 / 2 ...
    tracks[3].disc_number, tracks[3].track_number = 2, 2
    d = al.build_diff(ctx_for(tracks), rel)
    for td in d.tracks:
        for f in td.fields:
            f.ticked = f.key in ("disc_no", "track_no")
    ch = al.plan_changes(d)
    c3 = next(c for c in ch if c.track is tracks[2])                  # ... without the total: MusicBrainz has 2 discs
    assert c3.override_form["disc_no"] == 2 and c3.override_form["disc_total"] == 2
    assert c3.file_values["disc_no"] == 2 and c3.file_values["disc_total"] == 2


# ---- candidates: telling editions apart, the barcode as catalog number ---------------------------------------------------
@pytest.mark.parametrize("cat,barcode,want", [
    ("4943674391234", "4943674391234", ""),
    ("4943674391234", "", "4943674391234"),                 # no barcode to compare: nothing to say
    ("123456789012", "0123456789012", ""),                  # UPC / EAN differ by a leading 0 only
    ("01 2345 67890 12", "0123456789012", ""),
    ("WPCR-18722", "4943674391234", "WPCR-18722"),
    ("12345", "4943674391234", "12345"),
    ("4943674391235", "4943674391234", "4943674391235"),    # digits, but another number: kept
])
def test_catalog_number_is_never_the_barcode(cat, barcode, want):
    assert cd_meta.sane_catalog(cat, barcode) == want


def test_release_parsing_drops_a_barcode_catalog_number_and_takes_the_next_one():
    r = release(cat="4943674391234", barcode="4943674391234")
    assert cd_meta.parse_full_release(r).catalog_no == ""
    r["label-info"].append({"catalog-number": "WPCR-1", "label": {"name": "L"}})
    assert cd_meta.parse_full_release(r).catalog_no == "WPCR-1"


def test_lookup_does_not_propose_the_barcode_as_catalog_number():
    rel = cd_meta.parse_full_release(release(cat="4943674391234", barcode="4943674391234"))
    d = al.build_diff(ctx_for(), rel)
    assert "catalog_no" not in [f.key for f in d.album]
    rel.catalog_no = "4943674391234"                          # even when a release object carries it
    assert "catalog_no" not in [f.key for f in al.build_diff(ctx_for(), rel).album]


def cand(mbid, score=1.0, **kw):
    r = cd_meta.parse_full_release(release(mbid, **kw))
    return al.Candidate(r, score)


def test_identical_candidates_collapse_into_the_best_one():
    a = cand("aaaaaa-1", 9.0, country="XW", barcode="111111111111", cat="C1")
    b = cand("bbbbbb-2", 8.0, country="XW", barcode="111111111111", cat="C1")
    c = cand("cccccc-3", 7.0, country="XW", barcode="222222222222", cat="C1")     # another barcode: stays
    out = al.collapse_identical([a, b, c])
    assert [x.release.mbid for x in out] == ["aaaaaa-1", "cccccc-3"] and out[0].same_editions == 1 and out[1].same_editions == 0


def test_candidate_card_shows_date_country_label_cat_barcode_format_disc_layout_status():
    from moum_player.ui.album_lookup_panel import candidate_lines, disc_layout_text

    r = two_disc_release("two", country="XW", cat="CAT-1", barcode="123456789012")
    r["status"] = "Promotion"
    c = al.Candidate(cd_meta.parse_full_release(r), 1.0)
    c.same_editions = 1
    title, facts, extra = candidate_lines(c)
    assert facts == "2024-06-07 · XW · Warner Music Japan · CAT-1 · 123456789012 · Digital Media"
    assert extra == "2 discs · 2+2 tracks · Promotion · +1 identical edition"
    one = cd_meta.parse_full_release(release("one"))
    assert disc_layout_text(one) == "4 tracks"
    assert "Official" not in candidate_lines(al.Candidate(one))[2]


def test_candidate_panel_collapses_and_selects_the_best(qtbot, ja):
    from moum_player.ui.album_lookup_panel import AlbumLookupPanel

    panel = AlbumLookupPanel([("ブラット", "x")])
    qtbot.addWidget(panel)
    a = cand("aaaaaa-1", 9.0, country="XW")
    b = cand("bbbbbb-2", 8.0, country="XW")
    panel.set_candidates([a, b], ctx_for())
    assert len(panel.rows) == 1 and panel.chosen() == 0 and panel.cands[0] is a
    assert "同一のエディション +1件" in panel.rows[0].extra and panel.rows[0].hint == "aaaa-1"
    panel.grab()


def test_find_candidates_gives_disc_layout_and_date(qtbot):
    f = MbFake([two_disc_release("two")])
    got = al.find_candidates(ctx_for(), f)
    r = got[0].release
    assert r.disc_tracks == [2, 2] and r.date == "2024-06-07" and r.format == "Digital Media"


# ---- cover sizes -----------------------------------------------------------------------------------------------------------
def test_image_size_png_and_jpeg():
    assert cover_fetch.image_size(png_bytes(120, 90)) == (120, 90)
    img = QImage(64, 48, QImage.Format.Format_RGB32)
    img.fill(QColor("red"))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPG")
    assert cover_fetch.image_size(bytes(ba)) == (64, 48)
    assert cover_fetch.image_size(bytes(ba)[:200]) == (64, 48)            # the start of the file is enough
    assert cover_fetch.image_size(b"junk") is None and cover_fetch.image_size(None) is None


class HeadFetcher:
    def __init__(self, sizes):
        self.sizes, self.calls = sizes, []

    def get_head(self, url, n=0):
        self.calls.append(url)
        if url not in self.sizes:
            raise LookupError(url)
        v = self.sizes[url]
        if isinstance(v, Exception):
            raise v
        return png_bytes(*v)[:64]


def C(kind="itunes_upc", source="itunes", url="u", title="Brat", artist="Charli xcx", **kw):
    return CoverCandidate(source, url, url + "-t", title, artist, kind=kind, **kw)


def test_probe_sizes_measured_then_head_then_known_approximate():
    from moum_player.library.online_lookup import OfflineError

    full = C(url="a", full=png_bytes(30, 30))
    head = C(url="b")
    gone = C(url="g", thumb=png_bytes(250, 250))
    down = C("deezer", "deezer", url="d")
    mb = C("release", "musicbrainz", url="m")
    f = HeadFetcher({"b": (1200, 1200), "d": OfflineError("x"), "m": OfflineError("x")})
    cover_fetch.probe_sizes([full, head, gone, down, mb], f)
    assert (full.size, full.size_approx) == ((30, 30), False) and "a" not in f.calls
    assert (head.size, head.size_approx) == ((1200, 1200), False)
    assert (gone.size, gone.size_approx) == ((250, 250), False)           # no big picture: the thumbnail is what is stored
    assert (down.size, down.size_approx) == ((1000, 1000), True)
    assert (mb.size, mb.size_approx) == ((1200, 1200), True)
    plain = C(url="z")
    cover_fetch.probe_sizes([plain], object())                            # a fetcher that cannot do heads: approximate
    assert (plain.size, plain.size_approx) == ((1000, 1000), True)


def sized(w, h=None, **kw):
    c = C(**kw)
    c.size = (w, h or w)
    return c


def test_clearly_better_threshold():
    cur = (600, 600)
    assert cover_fetch.clearly_better(sized(900), cur, "Brat", "Charli xcx")              # exactly 1.5x
    assert not cover_fetch.clearly_better(sized(899), cur, "Brat", "Charli xcx")
    assert not cover_fetch.clearly_better(sized(1200, 1100), cur, "Brat", "Charli xcx")   # not square (8 %)
    assert cover_fetch.clearly_better(sized(1200, 1150), cur, "Brat", "Charli xcx")       # 4 %
    assert not cover_fetch.clearly_better(sized(1200, kind="itunes", title="Brat (Deluxe)"), cur, "Brat", "Charli xcx")
    assert cover_fetch.clearly_better(sized(1200, kind="itunes"), cur, "brat", "CHARLI XCX")   # exact, spelling aside
    assert not cover_fetch.clearly_better(sized(1200, kind="itunes", artist="Someone"), cur, "Brat", "Charli xcx")
    assert not cover_fetch.clearly_better(sized(1200, kind="alt_itunes_upc"), cur, "Brat", "Charli xcx")  # another edition
    assert not cover_fetch.clearly_better(sized(1200), None, "Brat", "Charli xcx")
    guessed = sized(1200, kind="itunes_upc")
    guessed.size_approx = True                                                           # a guessed size never counts
    assert not cover_fetch.clearly_better(guessed, cur, "Brat", "Charli xcx")
    assert not cover_fetch.clearly_better(sized(1200, kind="itunes"), cur, "Brat", "")     # no artist: not "exact"
    nosize = C()
    assert not cover_fetch.clearly_better(nosize, cur, "Brat", "Charli xcx")


def test_pick_better_prefers_barcode_then_larger():
    exact_big = sized(1500, kind="itunes", url="e")
    bc_small = sized(1000, kind="deezer_upc", source="deezer", url="b")
    bc_big = sized(1200, kind="itunes_upc", url="bb")
    cur = (500, 500)
    assert cover_fetch.pick_better([exact_big, bc_small], cur, "Brat", "Charli xcx") is bc_small
    assert cover_fetch.pick_better([exact_big, bc_small, bc_big], cur, "Brat", "Charli xcx") is bc_big
    assert cover_fetch.pick_better([exact_big], (1100, 1100), "Brat", "Charli xcx") is None
    assert cover_fetch.pick_better([], cur, "Brat", "Charli xcx") is None


def test_cover_panel_pre_picks_the_better_one_and_shows_sizes(qtbot, tmp_path, ja):
    from moum_player.ui.online_panels import CoverPanel, size_caption

    cur = tmp_path / "cover.png"
    cur.write_bytes(png_bytes(500, 500))
    need = cover_fetch.AlbumNeed("brat", "Brat", "Charli xcx", [str(tmp_path / "a.flac")], art_path=str(cur))
    need.current_size = cover_fetch.current_cover_size(str(cur))
    assert need.current_size == (500, 500)
    good = sized(1000, kind="itunes_upc", url="good", thumb=png_bytes(20, 20))
    other = sized(300, kind="itunes", url="other", thumb=png_bytes(20, 20))
    approx = sized(1000, kind="deezer", source="deezer", url="appr", thumb=png_bytes(20, 20))
    approx.size_approx = True
    need.better = cover_fetch.pick_better([other, good, approx], need.current_size, "Brat", "Charli xcx").full_url
    assert need.better == "good"
    panel = CoverPanel([need])
    qtbot.addWidget(panel)
    row = panel.rows[0]
    row.set_candidates([other, good, approx])
    assert [t.better for t in row.thumbs] == [False, True, False]
    assert row.choice() is good and not row.skip.isChecked()
    assert [t.caption for t in row.thumbs] == ["300×300", "1000×1000", "約1000×1000"]
    assert row.cur_size.text() == "500×500"
    assert size_caption((1200, 1200)) == "1200×1200"
    panel.grab()
    # nothing clearly better: the current cover is kept (Skip)
    need2 = cover_fetch.AlbumNeed("b2", "Brat", "Charli xcx", [str(tmp_path / "a.flac")], art_path=str(cur))
    panel2 = CoverPanel([need2])
    qtbot.addWidget(panel2)
    panel2.rows[0].set_candidates([other])
    assert panel2.rows[0].skip.isChecked()


def test_release_status_is_japanese(ja):
    from moum_player.ui.album_lookup_panel import candidate_lines

    r = cd_meta.parse_full_release(release("s"))
    r.status = "Promotion"
    assert "プロモーション盤" in candidate_lines(al.Candidate(r))[2]
