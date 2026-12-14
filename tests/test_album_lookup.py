"""Look up album info online: the matching / ranking / comparison (library/album_lookup.py) and the window
(ui/album_lookup_panel.py, ui/online_tools.py): candidates, the choice updating the comparison, ticks, apply into
player.db and the files, Undo, Japanese. A fake MusicBrainz only - no network; tmp data only."""
import hashlib

import pytest
from PySide6.QtWidgets import QApplication

from moum_player.library import album_lookup as al
from moum_player.library import cache, overrides, tag_writer
from moum_player.library.models import Track
from moum_player.library.player_db import Override
from moum_player.ui import i18n, online_tools
from p2_helpers import make_song
from synth import make_deck_db
from test_p2_ui import build

CHARLI = {"id": "charli-id", "name": "Charli xcx", "sort-name": "Charli xcx"}
JP_ARTIST = "チャーリー・エックスシーエックス"
KATA = ["360", "クラブ・クラシックス", "ヴォーグ・ステップ", "ボーナス・トラック"]
ENG = ["360", "Club classics", "Vogue step", "ボーナス・トラック"]       # the bonus track has no non-Japanese counterpart


def _credit(join="", english=False):
    return [{"name": "Charli xcx" if english else JP_ARTIST, "joinphrase": join, "artist": CHARLI}]


def release(mbid="jp-release", title="ブラット", group_title="brat", n=4, length_ms=1000, country="JP", cat="WPCR-18722",
            label="Warner Music Japan", barcode="4943674391234", date="2024-06-07", katakana=True, genres=True,
            english=False):
    """`english`: the release as MusicBrainz has it with English names (title, track titles and credit); else the Japan
    edition prints katakana (the default), and everything is taken exactly as printed."""
    if english:
        title, katakana = "brat", False
    names = list(zip(KATA, ENG)) + [(f"Extra {i}", f"Extra {i}") for i in range(n)]
    tracks = [{"position": i + 1, "number": str(i + 1), "title": names[i][0] if katakana else names[i][1],
               "length": length_ms, "artist-credit": _credit(english=english),
               "recording": {"id": f"{mbid}-rec{i + 1}", "title": names[i][1], "length": length_ms}} for i in range(n)]
    return {"id": mbid, "title": title, "date": date, "country": country, "barcode": barcode,
            "artist-credit": _credit(english=english),
            "release-group": {"id": "brat-group", "title": group_title, "primary-type": "Album",
                              "first-release-date": date, "genres": [{"name": "hyperpop", "count": 4}] if genres else []},
            "label-info": [{"catalog-number": cat, "label": {"name": label}}],
            "media": [{"position": 1, "format": "CD", "tracks": tracks}]}


class MbFake:
    """musicbrainz.org/ws/2/release (search and lookup) from a dict of releases; every request is recorded."""

    def __init__(self, releases=None, offline=False, scores=None, primary=None):
        self.primary = primary                          # ids the name / barcode search returns (None = all); rgid: all
        self.releases = {r["id"]: r for r in (releases if releases is not None else [release()])}
        self.scores = scores or {}
        self.offline = offline
        self.log: list[tuple[str, dict]] = []

    def get_json(self, url, params=None):
        self.log.append((url, dict(params or {})))
        if self.offline:
            from moum_player.library.online_lookup import OfflineError

            raise OfflineError("no network")
        if url.rstrip("/") == al.MB_RELEASE_URL.rstrip("/"):
            q = (params or {}).get("query", "")
            hits = [{"id": r["id"], "score": self.scores.get(r["id"], 100), "title": r["title"],
                     "release-group": {"id": r["release-group"]["id"]},
                     "media": [{"track-count": len(m["tracks"])} for m in r["media"]]}
                    for r in self.releases.values()
                    if q.startswith("rgid:") or self.primary is None or r["id"] in self.primary]
            return {"releases": hits}
        mbid = url.rsplit("/", 1)[-1]
        if mbid not in self.releases:
            raise LookupError(url)
        return self.releases[mbid]

    def get_bytes(self, url):
        raise LookupError(url)

    def searches(self):
        return [p["query"] for u, p in self.log if "query" in p]

    def lookups(self):
        return [u.rsplit("/", 1)[-1] for u, p in self.log if "query" not in p]


def local_tracks(n=4, album="ブラット", artist=JP_ARTIST, titles=KATA, seconds=1.0, numbers=True, **kw):
    out = []
    for i in range(n):
        out.append(Track(id=i + 1, path=f"/m/{i}.flac", title=titles[i] if i < len(titles) else f"X{i}", artist=artist,
                         album=album, duration=seconds, track_number=i + 1 if numbers else None, **kw))
    return out


def ctx_for(tracks=None, **kw):
    return al.make_context("k", "ブラット", JP_ARTIST, tracks or local_tracks(), read=lambda p: {}, **kw)


# ---- matching, ranking ---------------------------------------------------------------------------------------------
def test_tracks_match_by_number_or_by_order():
    from moum_player.library import cd_meta

    rel = cd_meta.parse_full_release(release())
    pairs = al.match_tracks(ctx_for().tracks, rel.tracks)
    assert [m.number for _l, m in pairs] == [1, 2, 3, 4]
    lt = ctx_for(local_tracks(numbers=False)).tracks                        # no numbers: the order of the files
    assert [m.number for _l, m in al.match_tracks(lt, rel.tracks)] == [1, 2, 3, 4]
    short = ctx_for(local_tracks(3, numbers=False)).tracks                  # no numbers, another count: by title
    assert [m.number for _l, m in al.match_tracks(short, rel.tracks)] == [1, 2, 3]
    plain = [t for t in local_tracks(3, numbers=False, titles=["x", "y", "z"])]
    assert [m for _l, m in al.match_tracks(ctx_for(plain).tracks, rel.tracks)] == [None, None, None]   # nothing to go by
    en = cd_meta.parse_full_release(release(english=True))
    eng = ctx_for(local_tracks(2, numbers=False, titles=["Club Classics", "vogue step (live)"])).tracks
    assert [m.number for _l, m in al.match_tracks(eng, en.tracks)] == [2, 3]


def test_release_id_in_the_files_gives_one_exact_candidate_without_a_search():
    f = MbFake()
    tracks = local_tracks()
    ctx = al.make_context("k", "x", "y", tracks, read=lambda p: {"mb_release_id": "jp-release", "barcode": "123"})
    got = al.find_candidates(ctx, f)
    assert [(c.release.mbid, c.exact) for c in got] == [("jp-release", True)]
    assert f.searches() == [] and f.lookups() == ["jp-release"]


def test_barcode_then_name_search_and_the_ranking_by_track_count_and_length():
    f = MbFake([release("a", n=4, length_ms=1000), release("b", n=4, length_ms=90000, country="GB", cat="X"),
                release("c", n=15, length_ms=1000, country="US")])
    got = al.find_candidates(ctx_for(), f)
    assert [c.release.mbid for c in got] == ["a", "b", "c"]               # same count + close lengths > same count > other count
    assert got[0].score > got[1].score > got[2].score
    q = f.searches()[0]
    assert q.startswith('release:"ブラット"') and f'artist:"{JP_ARTIST}"' in q
    assert [u for u, p in f.log if "query" in p][0] == al.MB_RELEASE_URL
    # a barcode in the files is searched first
    f2 = MbFake([release("a")])
    ctx = al.make_context("k", "ブラット", JP_ARTIST, local_tracks(), read=lambda p: {"barcode": "4943674391234"})
    al.find_candidates(ctx, f2)
    assert f2.searches()[0] == 'barcode:"4943674391234"'


def test_the_other_editions_of_the_release_group_are_offered_too():
    f = MbFake([release("a"), release("b", title="BRAT", country="US", katakana=False),
                release("c", title="BRAT", country="GB", katakana=False)], primary=["a"])
    got = al.find_candidates(ctx_for(), f)
    assert {c.release.mbid for c in got} == {"a", "b", "c"} and got[0].release.mbid == "a"
    assert f.searches()[-1] == "rgid:brat-group" and sorted(f.lookups()) == ["a", "b", "c"]
    only = MbFake([release("a")], primary=["a"])                          # no other edition: one candidate
    assert [c.release.mbid for c in al.find_candidates(ctx_for(), only)] == ["a"]


def test_at_most_five_candidates_and_nothing_found():
    f = MbFake([release(f"r{i}", country=f"C{i}") for i in range(8)])
    assert len(al.find_candidates(ctx_for(), f)) == 5
    assert al.find_candidates(ctx_for(), MbFake([], scores={})) == []
    low = MbFake([release("a")], scores={"a": 30})                          # a poor search score is no match
    assert al.find_candidates(ctx_for(), low) == []
    nameless = al.make_context("k", "", "", local_tracks(), read=lambda p: {})
    assert al.find_candidates(nameless, MbFake()) == []                      # nothing to search with


# ---- the comparison ---------------------------------------------------------------------------------------------------
def diff_of(tracks=None, rel=None, ov=None, key_of=None, tick_titles=False, tick_album=False):
    """The comparison with the English-named release (the files carry katakana tags)."""
    from moum_player.library import cd_meta

    ctx = al.make_context("k", "ブラット", JP_ARTIST, tracks or local_tracks(), ov, key_of, read=lambda p: {})
    return al.build_diff(ctx, cd_meta.parse_full_release(rel or release(english=True)), tick_titles=tick_titles,
                          tick_album=tick_album)


def fields(d):
    return {f.key: f for f in d.album}


def test_diff_proposes_the_titles_as_musicbrainz_prints_them_and_ticks_only_changes():
    d = diff_of(rel=release())
    f = fields(d)
    # the release title and the credited name are katakana as MusicBrainz prints them: nothing swapped
    assert [(x.key, x.current, x.proposed) for x in d.album] == [
        ("album", "ブラット", "ブラット"), ("album_artist", "", JP_ARTIST), ("year", None, 2024),
        ("genre", "", "Hyperpop"), ("label", "", "Warner Music Japan"), ("catalog_no", "", "WPCR-18722")]
    assert not f["album"].changed and not f["album"].ticked
    assert all(x.ticked and x.changed for x in d.album if x.key != "album") and f["album_artist"].empty_current
    titles = {td.local.track_no: x for td in d.tracks for x in td.fields if x.key == "title"}
    assert all(x.proposed == x.current and not x.changed for x in titles.values())      # katakana titles imported unchanged
    assert not any(x.changed for td in d.tracks for x in td.fields if x.key == "artist")


def test_a_katakana_proposal_is_offered_unchanged_for_a_latin_title():
    ctx = ctx_for(local_tracks(titles=["360", "Club Classics", "Vogue Step", "x"]))
    from moum_player.library import cd_meta

    d = al.build_diff(ctx, cd_meta.parse_full_release(release()))
    t = _title_fields(d)
    assert t[2].proposed == "クラブ・クラシックス" and t[2].changed and not t[2].ticked    # kept unless the user ticks it


def test_a_value_you_edited_is_shown_but_not_ticked_and_the_same_value_is_not_listed():
    tracks = local_tracks(album="brat", titles=["360", "Club Classics", "Vogue step", "x"])   # year / genre empty
    ov = {"/m/1.flac": Override(path="/m/1.flac", title="Club Classics"), "/m/0.flac": Override(path="/m/0.flac", album="brat")}
    d = diff_of(tracks, ov=ov, key_of=lambda t: t.path)
    f = fields(d)
    assert not f["album"].changed and f["album"].current == "brat" and not f["album"].ticked      # already the same
    t1 = next(td for td in d.tracks if td.local.track_no == 2)
    title = next(x for x in t1.fields if x.key == "title")
    assert title.hand and title.changed and not title.ticked                                      # edited: shown, not ticked
    assert f["year"].ticked and f["year"].empty_current                                            # empty: ticked
    # a hand-edited value that is EMPTY now is still ticked
    tracks2 = local_tracks(titles=["", "", "", ""])
    ov2 = {"/m/0.flac": Override(path="/m/0.flac", title="")}
    d2 = diff_of(tracks2, ov=ov2, key_of=lambda t: t.path)
    assert next(x for x in d2.tracks[0].fields if x.key == "title").ticked


def test_track_and_disc_numbers_with_totals():
    tracks = local_tracks(titles=ENG)
    ctx = al.make_context("k", "ブラット", JP_ARTIST, tracks, read=lambda p: {"track_total": 0, "disc_total": 0})
    from moum_player.library import cd_meta

    rel = cd_meta.parse_full_release(release())
    d = al.build_diff(ctx, rel)
    no = next(x for x in d.tracks[0].fields if x.key == "track_no")
    assert (no.current, no.proposed) == ((1, 0), (1, 4)) and al.show(no.proposed) == "1/4"
    assert not any(x.key == "disc_no" for td in d.tracks for x in td.fields)     # a single-disc release, no disc tag
    two = release()
    two["media"].append({"position": 2, "format": "CD", "tracks": [two["media"][0]["tracks"][0]]})
    d2 = al.build_diff(ctx, cd_meta.parse_full_release(two))
    disc = next(x for x in d2.tracks[0].fields if x.key == "disc_no")
    assert disc.proposed == (1, 2) and rel.disc_total == 1


def test_plan_changes_splits_the_player_values_from_the_file_values_and_adds_the_ids():
    d = diff_of(tick_titles=True, tick_album=True)
    changes = al.plan_changes(d)
    assert len(changes) == 4
    c = changes[1]                                                        # "Club classics"
    assert c.override_form == {"album": "brat", "album_artist": "Charli xcx", "year": 2024, "genre": "Hyperpop",
                               "label": "Warner Music Japan", "catalog_no": "WPCR-18722", "title": "Club classics",
                               "artist": "Charli xcx", "track_no": 2}
    assert c.file_values["track_total"] == 4 and c.file_values["mb_release_id"] == "jp-release"
    assert (c.file_values["mb_group_id"], c.file_values["barcode"]) == ("brat-group", "4943674391234")
    assert "compilation" not in c.file_values
    d.album[0].ticked = False                                             # one album field unticked: not applied
    assert "album" not in al.plan_changes(d)[1].override_form
    for f in d.album + [x for td in d.tracks for x in td.fields]:
        f.ticked = False
    assert al.plan_changes(d) == []                                       # nothing ticked: nothing to do


def test_a_various_artists_release_sets_the_compilation_flag():
    from moum_player.library import cd_meta

    va = release(english=True)
    va["artist-credit"] = [{"name": "Various Artists", "joinphrase": "",
                            "artist": {"id": cd_meta.VARIOUS_ARTISTS_MBID, "name": "Various Artists"}}]
    ctx = al.make_context("k", "ブラット", JP_ARTIST, local_tracks(), read=lambda p: {})
    d = al.build_diff(ctx, cd_meta.parse_full_release(va))
    assert next(x for x in d.album if x.key == "album_artist").proposed == "Various Artists"
    assert all(c.file_values.get("compilation") is True for c in al.plan_changes(d))
    assert next(x for x in d.tracks[0].fields if x.key == "artist").proposed == "Charli xcx"   # per-track artists stay


# ---- the window --------------------------------------------------------------------------------------------------------
def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def library(tmp_path, deck_db_path, extra=()):
    """The brat album with katakana tags (4 flac files of 1 s), and optionally other albums: [(album, artist, titles)]."""
    tracks = []
    for i in range(4):
        f = make_song(tmp_path / "m" / f"{i + 1:02d}.flac", KATA[i], JP_ARTIST, "ブラット", track=i + 1, value=0.05 + i / 50)
        tracks.append({"rel_path": str(f), "title": KATA[i], "artist": JP_ARTIST, "album": "ブラット", "duration_sec": 1.0,
                       "track_number": i + 1, "file_format": "flac"})
    for album, artist, titles in extra:
        for i, t in enumerate(titles):
            f = make_song(tmp_path / "m2" / album / f"{i + 1:02d}.flac", t, artist, album, track=i + 1)
            tracks.append({"rel_path": str(f), "title": t, "artist": artist, "album": album, "duration_sec": 1.0,
                           "track_number": i + 1, "file_format": "flac"})
    make_deck_db(deck_db_path, tracks)


@pytest.fixture
def fake(monkeypatch):
    f = MbFake([release("jp-release", english=True), release("us-release", title="brat", n=4, country="US", cat="", label="Atlantic",
                                                katakana=False, length_ms=500, barcode="075678633478")],
               scores={"jp-release": 100, "us-release": 95})
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    return f


def brat_key(win):
    return cache.album_key(next(t for t in win.cache.tracks if t.album == "ブラット"))


def start(win, keys=None):
    panel = win.open_album_lookup(keys if keys is not None else [brat_key(win)])
    online_tools.wait(win)
    return panel


def test_menu_lookup_shows_candidates_with_the_best_chosen_and_english_titles(qtbot, tmp_path, deck_db_path, fake):
    library(tmp_path, deck_db_path)
    win = build(qtbot)
    panel = start(win)
    assert panel is win.overlay.panel and not panel.busy()
    assert sorted(c.release.mbid for c in panel.cands) == ["jp-release", "us-release"]
    assert panel.chosen() == 0 and panel.rows[0].isChecked() and panel.rows[0].best
    best = panel.cands[0]
    assert best.release.mbid == "jp-release"          # the same track count, lengths closer to the files' 1 s
    assert panel.diff is not None and panel.diff.release.mbid == best.release.mbid
    assert [x.proposed for x in panel.diff.album][:1] == ["brat"]              # the release title as printed
    assert panel.apply_btn.isEnabled() and len(panel.diff_box.boxes) >= 6
    row = panel.rows[0]
    assert "4 tracks" in row.meta and row.title.startswith("brat")
    assert "JP" in row.meta and "Warner Music Japan" in row.meta and "WPCR-18722" in row.meta and "CD" in row.meta
    assert "2024" in row.meta
    assert len(fake.searches()) == 2 and fake.searches()[1] == "rgid:brat-group"   # the name, then the other editions


def test_choosing_another_candidate_updates_the_comparison(qtbot, tmp_path, deck_db_path, fake):
    library(tmp_path, deck_db_path)
    win = build(qtbot)
    panel = start(win)
    first = {x.key: x.proposed for x in panel.diff.album}
    other = 1 - panel.chosen()
    panel.rows[other].click()
    assert panel.chosen() == other and panel.diff.release.mbid == panel.cands[other].release.mbid
    second = {x.key: x.proposed for x in panel.diff.album}
    assert first != second                                                   # label / catalog no differ between the two
    assert {first["label"], second["label"]} == {"Warner Music Japan", "Atlantic"}
    # the US release has English track titles; the Japan one is swapped back to them: both give the same title text
    td = next(t for t in panel.diff.tracks if t.local.track_no == 2)
    assert next(x for x in td.fields if x.key == "title").proposed == "Club classics"


def test_ticking_fields_and_tracks_changes_what_is_applied(qtbot, tmp_path, deck_db_path, fake):
    library(tmp_path, deck_db_path)
    win = build(qtbot)
    panel = start(win)
    box = panel.diff_box
    n_all = panel.diff.ticked_count()
    assert n_all > 6 and panel.apply_btn.isEnabled()
    cb, fd = next((c, f) for c, f in box.boxes if f.key == "genre")
    cb.setChecked(False)
    assert fd.ticked is False and panel.diff.ticked_count() == n_all - 1
    head, group = box.masters[0]                                             # the Album header ticks / unticks its fields
    head.setChecked(False)
    assert not any(f.ticked for f in panel.diff.album)
    head.setChecked(True)
    assert all(f.ticked for f in panel.diff.album if f.changed)
    track_head, tgroup = box.masters[1]
    track_head.setChecked(False)
    assert not any(f.ticked for _c, f in tgroup)
    for c, f in box.boxes:
        c.setChecked(False)
    assert panel.diff.ticked_count() == 0 and not panel.apply_btn.isEnabled()


def test_apply_saves_overrides_writes_the_files_with_the_ids_and_undo_restores_everything(
        qtbot, tmp_path, deck_db_path, fake, monkeypatch):
    library(tmp_path, deck_db_path)
    before_deck = sha(deck_db_path)
    win = build(qtbot)
    toasts = []
    real = win.show_toast
    monkeypatch.setattr(win, "show_toast", lambda text, *a, **kw: (toasts.append((text, kw)), real(text, *a, **kw)))
    files = sorted((tmp_path / "m").glob("*.flac"))
    old = {p: tag_writer.read_values(p) for p in files}
    panel = start(win)
    jp = next(i for i, c in enumerate(panel.cands) if c.release.mbid == "jp-release")
    panel.rows[jp].click()
    for c, f in panel.diff_box.boxes:
        c.setChecked(True)                                                   # titles are kept unless ticked
    panel.write_tags.setChecked(True)
    panel.apply_btn.click()
    online_tools.wait(win)
    assert win.overlay is None
    tracks = sorted((t for t in win.cache.tracks), key=lambda t: t.track_number)
    assert [t.title for t in tracks] == ["360", "Club classics", "Vogue step", "ボーナス・トラック"]
    assert {t.album for t in tracks} == {"brat"}
    assert {t.album_artist for t in tracks} <= {"", "Charli xcx"}            # equal to the artist: not an override (Edit's rule)
    assert {t.artist for t in tracks} == {"Charli xcx"} and {t.year for t in tracks} == {2024}
    assert {t.label for t in tracks} == {"Warner Music Japan"} and {t.catalog_no for t in tracks} == {"WPCR-18722"}
    assert {t.genre for t in tracks} == {"Hyperpop"}
    for p, t in zip(files, tracks):
        v = tag_writer.read_values(p)
        assert (v["title"], v["album"], v["album_artist"], v["artist"]) == (t.title, "brat", "Charli xcx", "Charli xcx")
        assert (v["year"], v["track_no"], v["track_total"]) == (2024, t.track_number, 4)
        assert (v["label"], v["catalog_no"], v["genre"]) == ("Warner Music Japan", "WPCR-18722", "Hyperpop")
        assert (v["mb_release_id"], v["mb_group_id"], v["barcode"]) == ("jp-release", "brat-group", "4943674391234")
    assert sha(deck_db_path) == before_deck                                  # moum deck's database: never written
    text, kw = toasts[-1]
    assert "4" in text and kw["actions"][0][0] == "Undo"
    kw["actions"][0][1]()                                                    # Undo
    online_tools.wait(win)
    QApplication.processEvents()
    tracks = sorted((t for t in win.cache.tracks), key=lambda t: t.track_number)
    assert [t.title for t in tracks] == KATA and {t.album for t in tracks} == {"ブラット"}
    assert {t.artist for t in tracks} == {JP_ARTIST} and not any(t.label for t in tracks)
    assert not win._ov or not any(win._key(t) in win._ov for t in tracks)
    for p in files:
        v, o = tag_writer.read_values(p), old[p]
        assert all(v[k] == o[k] for k in ("title", "artist", "album", "album_artist", "year", "label", "catalog_no",
                                          "genre", "track_no", "mb_release_id", "barcode"))
    assert sha(deck_db_path) == before_deck


def test_apply_without_writing_files_only_touches_the_player_library(qtbot, tmp_path, deck_db_path, fake):
    library(tmp_path, deck_db_path)
    win = build(qtbot)
    files = sorted((tmp_path / "m").glob("*.flac"))
    shas = [sha(p) for p in files]
    panel = start(win)
    panel.album_box.setChecked(True)                                      # an album name the files already have is kept otherwise
    panel.write_tags.setChecked(False)
    panel.apply_btn.click()
    online_tools.wait(win)
    assert {t.album for t in win.cache.tracks} == {"brat"}
    assert [sha(p) for p in files] == shas                                    # the files are untouched


def test_only_the_ticked_values_are_applied(qtbot, tmp_path, deck_db_path, fake):
    library(tmp_path, deck_db_path)
    win = build(qtbot)
    panel = start(win)
    for c, f in panel.diff_box.boxes:
        c.setChecked(f.key == "title")                                        # titles only (ticked by hand)
    panel.write_tags.setChecked(False)
    panel.apply_btn.click()
    online_tools.wait(win)
    tracks = sorted(win.cache.tracks, key=lambda t: t.track_number)
    assert [t.title for t in tracks][1:3] == ["Club classics", "Vogue step"]
    assert {t.album for t in tracks} == {"ブラット"} and {t.artist for t in tracks} == {JP_ARTIST}


def test_offline_no_match_and_online_off(qtbot, tmp_path, deck_db_path, monkeypatch):
    library(tmp_path, deck_db_path)
    win = build(qtbot)
    off = MbFake(offline=True)
    monkeypatch.setattr(online_tools, "FETCHER", lambda: off)
    panel = start(win)
    assert not panel.busy() and not panel.apply_btn.isEnabled()
    assert "connection" in panel.bar.status.text().lower()
    win.close_overlay()
    none = MbFake([])
    monkeypatch.setattr(online_tools, "FETCHER", lambda: none)
    panel = start(win)
    assert panel.cands == [] and "No release found" in panel.bar.status.text() and not panel.apply_btn.isEnabled()
    win.close_overlay()
    win.set_setting("online_lookup", False)
    quiet = MbFake()
    monkeypatch.setattr(online_tools, "FETCHER", lambda: quiet)
    panel = start(win)
    assert not panel.bar.btn.isEnabled() and quiet.log == []


def test_several_albums_one_at_a_time_with_one_undo(qtbot, tmp_path, deck_db_path, monkeypatch):
    library(tmp_path, deck_db_path, extra=[("Other", "Someone", ["a", "b"])])
    other = release("other-rel", title="Other", group_title="Other", n=2, katakana=False)
    other["artist-credit"] = [{"name": "Someone", "joinphrase": "", "artist": {"name": "Someone"}}]
    f = MbFake([release("jp-release", english=True), other])
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    win = build(qtbot)
    toasts = []
    real = win.show_toast
    monkeypatch.setattr(win, "show_toast", lambda text, *a, **kw: (toasts.append((text, kw)), real(text, *a, **kw)))
    keys = win.selected_album_keys(win.cache.tracks)
    assert len(keys) == 2
    panel = start(win, keys)
    assert panel.skip_btn.isVisible() or not panel.isVisible()
    assert "1" in panel.heading.lines()[1] and "2" in panel.heading.lines()[1]
    first = panel.index
    panel.album_box.setChecked(True)
    panel.write_tags.setChecked(False)
    panel.apply_btn.click()
    online_tools.wait(win)
    assert panel.index == first + 1 and win.overlay is not None            # on to the next album
    panel.skip_btn.click()
    online_tools.wait(win)
    assert win.overlay is None
    assert toasts and toasts[-1][1]["actions"][0][0] == "Undo"
    assert {"brat", "Other"} == {t.album for t in win.cache.tracks}          # the first applied, the second skipped
    toasts[-1][1]["actions"][0][1]()
    online_tools.wait(win)
    assert {t.album for t in win.cache.tracks} == {"ブラット", "Other"}


def test_the_japanese_window_is_fully_japanese(qtbot, tmp_path, deck_db_path, fake):
    from test_japanese_ui import latin_words, shown_texts

    library(tmp_path, deck_db_path)
    win = build(qtbot)
    win.set_language("ja")
    i18n.clear_missing()
    panel = start(win)
    assert panel.heading.lines()[0] == "アルバム情報を調べる"
    assert not latin_words(panel.write_tags.text())
    QApplication.processEvents()
    panel.grab()
    leaks = {t[:60] for t in shown_texts(win.overlay) if latin_words(t)}
    data = {"brat", "Charli xcx", "Hyperpop", "Warner Music Japan", "WPCR-18722", "Atlantic", "Club classics",
            "Vogue step", "360", "US", "JP"}
    leaks = {t for t in leaks if not any(d in t for d in data)}               # the album's own names are data
    assert i18n.missing() == set(), i18n.missing()
    assert not leaks, leaks
    row_tags = {r.tag for r in panel.rows}
    assert row_tags <= {"", "最有力 · 一致度 高", "一致度 高", "一致度 中", "一致度 低", "最有力 · 一致度 中", "ファイルのリリース ID で一致"}
    assert any("一致度" in t for t in row_tags)
    assert panel.apply_btn.text() == "適用"
    win.close_overlay()
    win.open_settings("online")
    sp = win.settings_panel()
    assert "Use original-language titles for international releases" not in sp.controls
    texts = " ".join(shown_texts(sp))
    assert "原語" not in texts and "アルバム情報" in texts
    win.close_settings_window()


def test_menu_entries_exist(qtbot, tmp_path, deck_db_path, fake):
    library(tmp_path, deck_db_path)
    win = build(qtbot)
    names = win.actions_by_name
    assert names["album_info_all"].text().startswith("Look up info of all albums")
    win._sync_actions()
    assert not names["album_info_selected"].isEnabled()                      # nothing selected
    assert win.selected_album_keys(win.cache.tracks[:2]) == [brat_key(win)]
    win.open_album_lookup()                                                   # all albums
    online_tools.wait(win)
    assert win.overlay.panel.albums == [("ブラット", JP_ARTIST)]


def test_a_ticked_album_artist_is_kept_even_when_it_equals_the_artist_and_ids_never_erase():
    t = Track(id=1, path="/m/a.flac", title="x", artist=JP_ARTIST, album="ブラット", tag_album_artist=JP_ARTIST,
              album_artist=JP_ARTIST)
    o = overrides.override_for(t, None, {"artist": "Charli xcx", "album_artist": "Charli xcx"})
    assert o.album_artist == "Charli xcx" and o.artist == "Charli xcx"
    from moum_player.library import cd_meta

    rel = cd_meta.parse_full_release(release(barcode=""))
    ctx = al.make_context("k", "ブラット", JP_ARTIST, local_tracks(), read=lambda p: {})
    vals = al.plan_changes(al.build_diff(ctx, rel))[0].file_values
    assert vals["mb_release_id"] == "jp-release" and "barcode" not in vals


# ---- song titles that are already there are kept ---------------------------------------------------------------------
FEAT = ["360 featuring robyn & yung lean", "Club classics (feat. Someone)", "Vogue step ft. X", "Bonus track"]


def _title_fields(d):
    return {td.local.track_no: next((x for x in td.fields if x.key == "title"), None) for td in d.tracks}


def test_an_existing_title_is_kept_by_default_and_not_ticked():
    d = diff_of(local_tracks(titles=FEAT, album="brat", artist="Charli xcx"))
    t = _title_fields(d)
    assert (t[1].current, t[1].proposed) == ("360 featuring robyn & yung lean", "360")
    assert all(x is None or (x.changed and not x.ticked) for x in t.values())
    assert any(x is not None for x in t.values())
    plan = al.plan_changes(d)
    assert plan and all("title" not in c.file_values and "title" not in c.override_form for c in plan)
    # the other fields are still ticked and applied
    assert any(c.file_values.get("album") == "brat" or c.file_values.get("year") == 2024 for c in plan)
    assert all(c.file_values.get("track_total") == 4 or "track_total" not in c.file_values for c in plan)


def test_empty_and_file_name_like_titles_are_ticked():
    tracks = local_tracks(titles=["", "02", "Track 03", "Real title"], album="brat", artist="Charli xcx")
    tracks[1].path = "/m/02.flac"
    tracks[0].path = "/m/a.flac"
    d = diff_of(tracks)
    t = _title_fields(d)
    assert t[1].ticked and t[2].ticked and t[3].ticked
    assert t[4] is not None and not t[4].ticked                       # a real title, "Real title" != "Extra 0"
    from moum_player.library import tag_suggest

    assert tag_suggest.weak_title("Track 01", "/x/a.flac") and tag_suggest.weak_title("a", "/x/a.mp3")
    assert not tag_suggest.weak_title("360 featuring x", "/x/a.mp3")


def test_a_katakana_current_title_is_not_ticked_for_an_english_proposal():
    t = _title_fields(diff_of())
    assert t[2].changed and t[2].proposed == "Club classics" and not t[2].ticked      # the old kana rule is gone
    assert _title_fields(diff_of(tick_titles=True))[2].ticked


def test_a_katakana_proposal_is_ticked_only_by_the_setting():
    from moum_player.library import cd_meta

    rel = cd_meta.parse_full_release(release())
    ctx = ctx_for(local_tracks(titles=["360", "Club Classics", "ヴォーグ・ステップ", "x"]))
    plain = _title_fields(al.build_diff(ctx, rel))
    assert plain[3] is None or not plain[3].changed                       # the same katakana: nothing to change
    assert plain[2].proposed == "クラブ・クラシックス" and not plain[2].ticked
    ticked = _title_fields(al.build_diff(ctx, rel, tick_titles=True))
    assert ticked[2].ticked


def test_matching_by_title_ignores_feat_and_bracketed_parts():
    from moum_player.library import cd_meta

    rel = cd_meta.parse_full_release(release(katakana=False))
    local = ctx_for(local_tracks(3, numbers=False, titles=["Club classics featuring robyn", "Vogue step (feat. A & B)",
                                                         "360 ft. Someone"])).tracks
    assert [m.number for _l, m in al.match_tracks(local, rel.tracks)] == [2, 3, 1]
    assert al.strip_feat("Song (live) feat. X Y") == "Song"
    assert al.strip_feat("Without you") == "Without you"             # "with" only as a separate word


def test_the_hint_for_kept_titles_is_shown_in_the_window_and_in_japanese(qtbot, tmp_path, deck_db_path, fake):
    from test_japanese_ui import shown_texts

    library(tmp_path, deck_db_path, extra=[("brat", "Charli xcx", FEAT)])
    win = build(qtbot)
    key = cache.album_key(next(t for t in win.cache.tracks if t.album == "brat"))
    hint = "Song titles already in the files are kept. Tick to replace."
    panel = start(win, [key])
    assert hint in shown_texts(win.overlay)
    assert not any(f.ticked for td in panel.diff.tracks for f in td.fields if f.key == "title")
    win.close_overlay()
    win.set_language("ja")
    i18n.clear_missing()
    start(win, [key])
    ja = "ファイルにある曲名はそのまま残します。置き換えるときはチェックを入れてください。"
    assert ja in shown_texts(win.overlay) and i18n.missing() == set()
    win.close_overlay()


def test_the_disc_layout_ranks_a_double_cd_above_a_triple_vinyl_with_the_same_track_count():
    from moum_player.library import cd_meta

    def rel(mbid, layout):
        r = release(mbid, title="BRAT", katakana=False, n=0)
        tr = []
        n = 0
        for disc, count in enumerate(layout, 1):
            ts = []
            for k in range(count):
                n += 1
                ts.append({"position": k + 1, "number": str(k + 1), "title": f"Song {n}", "length": 1000,
                           "artist-credit": _credit(), "recording": {"id": f"{mbid}-{n}", "title": f"Song {n}", "length": 1000}})
            tr.append({"position": disc, "format": "CD", "tracks": ts})
        r["media"] = tr
        return r

    local = []
    n = 0
    for disc, count in ((1, 3), (2, 3)):
        for k in range(count):
            n += 1
            local.append(Track(id=n, path=f"/m/{n}.flac", title=f"Song {n}", artist="x", album="BRAT", duration=1.0,
                               track_number=k + 1, disc_number=disc))
    ctx = al.make_context("k", "BRAT", "x", local, read=lambda p: {})
    f = MbFake([rel("triple", (2, 2, 2)), rel("double", (3, 3))], scores={"triple": 100, "double": 90})
    got = al.find_candidates(ctx, f)
    assert [c.release.mbid for c in got] == ["double", "triple"]


def test_a_title_edited_by_hand_stays_unticked_and_an_empty_one_is_ticked():
    tracks = local_tracks(titles=["360", "Club Classics", "", "x"])
    ov = {"/m/1.flac": Override(path="/m/1.flac", title="Club Classics")}
    d = diff_of(tracks, ov=ov, key_of=lambda t: t.path)
    t = {td.local.track_no: x for td in d.tracks for x in td.fields if x.key == "title"}
    assert t[2].hand and t[2].changed and not t[2].ticked and t[3].ticked        # an empty title is ticked


def test_matching_by_title_prefers_the_whole_title_over_the_stripped_one():
    from moum_player.library import cd_meta

    rel = cd_meta.parse_full_release(release(katakana=False))
    rel.tracks[0].title = "Stay With Me"
    rel.tracks[1].title = "Stay"
    local = ctx_for(local_tracks(1, numbers=False, titles=["Stay"])).tracks
    got = al.match_tracks(local, rel.tracks)
    assert got[0][1].title == "Stay"


# ---- Tick song titles by default (setting lookup_tick_titles) ---------------------------------------------------------
def _diff_feat(tick):
    from moum_player.library import cd_meta

    ctx = ctx_for(local_tracks(titles=FEAT, album="brat", artist="Charli xcx"))
    return al.build_diff(ctx, cd_meta.parse_full_release(release()), None, None, tick)


def test_tick_titles_default_is_off_and_matches_the_old_behaviour(tmp_path):
    from moum_player.settings import DEFAULTS, Settings

    assert DEFAULTS["lookup_tick_titles"] is False
    old, new = _title_fields(diff_of(local_tracks(titles=FEAT, album="brat", artist="Charli xcx"))), _title_fields(_diff_feat(False))
    assert {n: (x.ticked if x else None) for n, x in old.items()} == {n: (x.ticked if x else None) for n, x in new.items()}
    assert not any(x.ticked for x in new.values() if x)
    p = tmp_path / "s.json"
    for bad in ("yes", 1, None):
        p.write_text('{"lookup_tick_titles": %s}' % ("null" if bad is None else repr(bad).replace("'", '"')), encoding="utf-8")
        assert Settings(p).get("lookup_tick_titles") is False
    p.write_text('{"lookup_tick_titles": true}', encoding="utf-8")
    assert Settings(p).get("lookup_tick_titles") is True


def test_tick_titles_on_ticks_changed_titles_but_not_hand_edited_ones():
    on = _title_fields(_diff_feat(True))
    assert all(x.ticked for x in on.values() if x) and any(x is not None for x in on.values())
    plan = al.plan_changes(_diff_feat(True))
    assert any(c.file_values.get("title") == "360" for c in plan)
    ov = {"/m/1.flac": Override(path="/m/1.flac", title=FEAT[1])}
    ctx = al.make_context("k", "brat", "Charli xcx", local_tracks(titles=FEAT, album="brat", artist="Charli xcx"), ov,
                          lambda t: t.path, read=lambda p: {})
    from moum_player.library import cd_meta

    d = al.build_diff(ctx, cd_meta.parse_full_release(release()), None, None, True)
    t = _title_fields(d)
    assert t[2].hand and not t[2].ticked and t[1].ticked
    al.retick_titles(d, False)
    assert not any(x.ticked for x in _title_fields(d).values() if x)
    al.retick_titles(d, True)
    assert t[2].hand and not t[2].ticked and t[1].ticked


def test_toggling_the_box_in_the_popup_reticks_hints_and_saves(qtbot, tmp_path, deck_db_path, fake):
    from test_japanese_ui import shown_texts

    library(tmp_path, deck_db_path, extra=[("brat", "Charli xcx", FEAT)])
    win = build(qtbot)
    key = cache.album_key(next(t for t in win.cache.tracks if t.album == "brat"))
    panel = start(win, [key])
    titles = lambda: [f for td in panel.diff.tracks for f in td.fields if f.key == "title"]
    assert titles() and not any(f.ticked for f in titles())
    assert win.settings.get("lookup_tick_titles") is False
    assert panel.tick_box.isVisibleTo(panel) and not panel.tick_box.isChecked()
    panel.tick_box.setChecked(True)
    assert all(f.ticked for f in titles()) and win.settings.get("lookup_tick_titles") is True
    qtbot.wait(50)
    assert "Changed song titles are ticked from the start. Untick the ones you want to keep." in shown_texts(win.overlay)
    assert all(cb.isChecked() for cb, fd in panel.diff_box.boxes if fd.key == "title")
    win.close_overlay()
    panel = start(win, [key])                                  # remembered: opens with the titles ticked
    assert panel.tick_titles and all(f.ticked for f in titles())
    win.close_overlay()


def test_tick_titles_strings_and_settings_row_are_japanese(qtbot, tmp_path, deck_db_path, fake):
    from test_japanese_ui import shown_texts

    library(tmp_path, deck_db_path, extra=[("brat", "Charli xcx", FEAT)])
    win = build(qtbot)
    win.set_setting("lookup_tick_titles", True)
    win.set_language("ja")
    i18n.clear_missing()
    key = cache.album_key(next(t for t in win.cache.tracks if t.album == "brat"))
    start(win, [key])
    t = shown_texts(win.overlay)
    assert "曲名に最初からチェックを入れる" in t
    assert "変わる曲名に最初からチェックが入っています。残すときはチェックを外してください。" in t
    assert i18n.missing() == set()
    win.close_overlay()
    from moum_player.ui.i18n_ja import JA

    row_hint = ("When on, changed song titles are ticked in the album info comparison, so they are replaced when you apply. "
                "Titles you edited by hand stay unticked, unless they are empty.")
    assert JA[row_hint].startswith("オンにすると、アルバム情報の比較で、変わる曲名に最初からチェックが入ります(反映すると置き換わります)。")
    assert i18n.translate("Tick song titles by default") == "曲名に最初からチェックを入れる"


def test_find_candidates_keeps_katakana_titles_and_names_as_musicbrainz_prints_them():
    f = MbFake([release("jp-release")])
    got = al.find_candidates(ctx_for(), f, stores=False)
    rel = got[0].release
    assert (rel.title, rel.artist) == ("ブラット", JP_ARTIST)
    assert [t.title for t in rel.tracks] == KATA


def test_a_japanese_artists_release_is_unchanged_in_the_lookup():
    from moum_player.library import cd_meta

    credit = [{"name": "宇多田ヒカル", "joinphrase": "", "artist": {"name": "宇多田ヒカル"}}]
    rel = release("u", title="初恋", group_title="初恋", n=2)
    rel["artist-credit"] = credit
    for t, name in zip(rel["media"][0]["tracks"], ("あなた", "Good Night")):
        t["title"] = t["recording"]["title"] = name
        t["artist-credit"] = credit
    got = cd_meta.parse_full_release(rel)
    assert (got.title, got.artist) == ("初恋", "宇多田ヒカル") and [t.title for t in got.tracks] == ["あなた", "Good Night"]


# ---- Tick the album name by default (setting lookup_tick_album) -----------------------------------------------------------
def _album_field(d):
    return next(f for f in d.album if f.key == "album")


def _diff_album(album, tick=False, ov=None, tracks=None):
    from moum_player.library import cd_meta

    ctx = al.make_context("k", album, "Charli xcx", tracks or local_tracks(album=album, artist="Charli xcx"), ov,
                          (lambda t: t.path) if ov else None, read=lambda p: {})
    return al.build_diff(ctx, cd_meta.parse_full_release(release(english=True)), None, None, False, tick)


def test_album_name_default_off_keeps_an_existing_name_but_ticks_empty_and_placeholders():
    from moum_player.settings import DEFAULTS

    assert DEFAULTS["lookup_tick_album"] is False
    f = _album_field(_diff_album("brat - 10th Anniversary Edition"))
    assert f.changed and not f.ticked and f.current == "brat - 10th Anniversary Edition"
    assert _album_field(_diff_album("")).ticked
    assert _album_field(_diff_album("Unknown Album")).ticked and _album_field(_diff_album("不明なアルバム")).ticked
    assert not _album_field(_diff_album("m")).ticked                          # the folder name (/m/0.flac) is no reason
    part = local_tracks(album="brat - Deluxe", artist="Charli xcx")
    part[3].album = ""                                                        # one song has no album name: filled in
    assert _album_field(_diff_album("brat - Deluxe", tracks=part)).ticked
    al_diff = _diff_album("brat - Deluxe", tracks=part)
    al.retick_album(al_diff, False)
    assert _album_field(al_diff).ticked
    assert not al.plan_changes(_diff_album("brat - 10th Anniversary Edition"))[0].override_form.get("album")


def test_album_name_on_ticks_a_changed_name_but_not_a_hand_edited_one():
    d = _diff_album("brat - 10th Anniversary Edition", True)
    assert _album_field(d).ticked and al.plan_changes(d)[0].override_form["album"] == "brat"
    ov = {f"/m/{i}.flac": Override(path=f"/m/{i}.flac", album="brat - 10th Anniversary Edition") for i in range(4)}
    d = _diff_album("brat - 10th Anniversary Edition", True, ov)
    f = _album_field(d)
    assert f.hand and not f.ticked
    al.retick_album(d, False)
    assert not f.ticked
    d2 = _diff_album("brat - 10th Anniversary Edition")
    al.retick_album(d2, True)
    assert _album_field(d2).ticked
    al.retick_album(d2, False)
    assert not _album_field(d2).ticked
    ov = {f"/m/{i}.flac": Override(path=f"/m/{i}.flac", album="") for i in range(4)}
    assert _album_field(_diff_album("", True, ov)).ticked                    # empty: ticked even when "edited"


def test_album_setting_is_validated(tmp_path):
    from moum_player.settings import Settings

    p = tmp_path / "s.json"
    for bad in ('"yes"', "1", "null"):
        p.write_text('{"lookup_tick_album": %s}' % bad, encoding="utf-8")
        assert Settings(p).get("lookup_tick_album") is False
    p.write_text('{"lookup_tick_album": true}', encoding="utf-8")
    assert Settings(p).get("lookup_tick_album") is True


def test_album_box_in_the_popup_reticks_hints_and_saves(qtbot, tmp_path, deck_db_path, fake):
    from test_japanese_ui import shown_texts

    library(tmp_path, deck_db_path)
    win = build(qtbot)
    key = brat_key(win)
    panel = start(win, [key])
    album = lambda: next(f for f in panel.diff.album if f.key == "album")
    assert album().changed and not album().ticked and win.settings.get("lookup_tick_album") is False
    assert panel.album_box.isVisibleTo(panel) and not panel.album_box.isChecked()
    assert "Album names already in the files are kept. Tick to replace." in shown_texts(win.overlay)
    panel.album_box.setChecked(True)
    assert album().ticked and win.settings.get("lookup_tick_album") is True
    qtbot.wait(50)
    assert "Changed album names are ticked from the start." in shown_texts(win.overlay)
    win.close_overlay()
    panel = start(win, [key])
    assert panel.tick_album and next(f for f in panel.diff.album if f.key == "album").ticked
    win.close_overlay()


def test_album_tick_strings_are_japanese(qtbot, tmp_path, deck_db_path, fake):
    from test_japanese_ui import shown_texts
    from moum_player.ui.i18n_ja import JA

    library(tmp_path, deck_db_path)
    win = build(qtbot)
    win.set_language("ja")
    i18n.clear_missing()
    key = brat_key(win)
    panel = start(win, [key])
    t = shown_texts(win.overlay)
    assert "アルバム名に最初からチェックを入れる" in t
    assert "ファイルにあるアルバム名はそのまま残します。置き換えるときはチェックを入れてください。" in t
    panel.album_box.setChecked(True)
    qtbot.wait(50)
    assert "変わるアルバム名に最初からチェックが入っています。" in shown_texts(win.overlay)
    assert i18n.missing() == set()
    win.close_overlay()
    row_hint = ("When on, a changed album name is ticked in the album info comparison, so it is replaced when you "
                "apply. An album name you edited by hand stays unticked, unless it is empty.")
    assert JA[row_hint] == ("オンにすると、アルバム情報の比較で、変わるアルバム名に最初からチェックが入ります(反映すると置き換わります)。"
                            "自分で編集したアルバム名は、空でなければチェックされません。")
    win.open_settings("online")
    assert "Tick the album name by default" in win.settings_panel().controls
