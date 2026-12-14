"""Titles, album names and artist names come exactly as the source gives them (library/cd_meta.py): a Japanese edition's
katakana stays katakana. Compilations with a different artist per track, the MusicBrainz ids in the files (tag_writer),
and the AccurateRip "online lookup is off" line. Mocked MusicBrainz JSON only: no network."""
import pytest

from fake_cd import FakeBackend, FakeCdDevice, FakeFetcher, small_toc, stub_encoder
from moum_player.library import cache, cd_meta, cd_rip, mb_names, tag_writer
from moum_player.library.models import Track
from test_tag_writer import make_file


# ---- the script detector ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, kana", [
    ("クラブ・クラシックス", True), ("ブラット", True), ("ひらがな", True), ("ｶﾀｶﾅ", True), ("Pretender (ヒゲダン)", True),
    ("椎名林檎", False), ("brat", False), ("Beyoncé", False), ("ー", False), ("A・B", False), ("", False),
])
def test_kana_detector(text, kana):
    assert mb_names.has_kana(text) is kana


# ---- the BRAT (Japan) release ---------------------------------------------------------------------------------------
CHARLI = {"id": "charli-id", "name": "Charli xcx", "sort-name": "Charli xcx"}
ARIANA = {"id": "ariana-id", "name": "Ariana Grande", "sort-name": "Grande, Ariana"}


def charli_credit(join=""):
    return {"name": "チャーリー・エックスシーエックス", "joinphrase": join, "artist": CHARLI}


def brat_jp(did: str, toc) -> dict:
    """A shortened WPCR-18722: katakana release and track titles, katakana artist credit, the recording titles, the
    release group "brat" and the artist's canonical name in the original language; track 3 has a guest, track 4 is a
    Japan-only bonus track whose recording is katakana too."""
    n = len(toc.audio_tracks)
    rows = [("360", "360", [charli_credit()]),
            ("クラブ・クラシックス", "Club classics", [charli_credit()]),
            ("ヴォーグ・ステップ (feat. アリアナ・グランデ)", "Vogue step (feat. Ariana Grande)",
             [charli_credit(" feat. "), {"name": "アリアナ・グランデ", "joinphrase": "", "artist": ARIANA}]),
            ("ボーナス・トラック", "ボーナス・トラック", [charli_credit()])][:n]
    tracks = [{"position": i + 1, "number": str(i + 1), "title": t, "length": 120000 + i * 1000,
               "artist-credit": credit,
               "recording": {"id": f"rec-{i + 1}", "title": rec, "length": 120000 + i * 1000, "artist-credit": credit}}
              for i, (t, rec, credit) in enumerate(rows)]
    rel = {"id": "jp-release", "title": "ブラット", "date": "2024-06-07", "country": "JP", "barcode": "4943674391234",
           "artist-credit": [charli_credit()],
           "release-group": {"id": "brat-group", "title": "brat", "primary-type": "Album",
                             "first-release-date": "2024-06-07", "genres": [{"name": "hyperpop", "count": 5}]},
           "label-info": [{"catalog-number": "WPCR-18722", "label": {"name": "Warner Music Japan"}}],
           "cover-art-archive": {"front": True},
           "media": [{"position": 1, "format": "CD", "discs": [{"id": did}], "tracks": tracks}]}
    return {"id": did, "releases": [rel]}


def release_of(data, toc):
    return cd_meta.parse_discid_response(data, cd_meta.disc_id(toc), toc)[0]


def test_brat_japan_edition_keeps_what_musicbrainz_prints():
    toc = small_toc(4)
    r = release_of(brat_jp(cd_meta.disc_id(toc), toc), toc)
    assert (r.title, r.artist) == ("ブラット", "チャーリー・エックスシーエックス")      # the release title, the credited name
    assert [t.title for t in r.tracks] == ["360", "クラブ・クラシックス",
                                           "ヴォーグ・ステップ (feat. アリアナ・グランデ)", "ボーナス・トラック"]
    assert [t.artist for t in r.tracks] == ["", "", "チャーリー・エックスシーエックス feat. アリアナ・グランデ", ""]
    assert (r.label, r.catalog_no, r.country, r.year, r.mbid, r.group_mbid) == (
        "Warner Music Japan", "WPCR-18722", "JP", 2024, "jp-release", "brat-group")


def test_a_japanese_artists_release_is_unchanged():
    toc = small_toc(2)
    credit = [{"name": "宇多田ヒカル", "joinphrase": "", "artist": {"name": "宇多田ヒカル"}}]
    rel = {"id": "u", "title": "初恋", "date": "2018-06-27", "artist-credit": credit,
           "release-group": {"id": "g", "title": "初恋"},
           "media": [{"position": 1, "discs": [{"id": cd_meta.disc_id(toc)}], "tracks": [
               {"position": 1, "title": "あなた", "artist-credit": credit,
                "recording": {"id": "r1", "title": "あなた"}},
               {"position": 2, "title": "Good Night", "artist-credit": credit,
                "recording": {"id": "r2", "title": "Good Night"}}]}]}
    r = release_of({"releases": [rel]}, toc)
    assert (r.title, r.artist) == ("初恋", "宇多田ヒカル")
    assert [t.title for t in r.tracks] == ["あなた", "Good Night"]
    # a credit in katakana of an artist whose canonical name is kanji stays as credited
    credit2 = [{"name": "ウタダヒカル", "joinphrase": "", "artist": {"name": "宇多田ヒカル"}}]
    rel["artist-credit"] = credit2
    assert release_of({"releases": [rel]}, toc).artist == "ウタダヒカル"


def test_lookup_requests_artist_credits_and_the_titles_are_as_given():
    toc = small_toc(4)
    f = FakeFetcher(brat_jp(cd_meta.disc_id(toc), toc))
    cd_meta.clear_cache()
    lk = cd_meta.lookup(toc, f)
    assert "artist-credits" in f.urls[0] and "recordings" in f.urls[0] and "release-groups" in f.urls[0]
    assert lk.releases[0].title == "ブラット" and lk.releases[0].tracks[1].title == "クラブ・クラシックス"
    cd_meta.clear_cache()


# ---- compilations: a different artist per track ---------------------------------------------------------------------
def va_release(did: str, toc) -> dict:
    va = [{"name": "Various Artists", "joinphrase": "", "artist": {"id": cd_meta.VARIOUS_ARTISTS_MBID,
                                                                   "name": "Various Artists"}}]
    a = lambda *parts: [{"name": n, "joinphrase": j, "artist": {"name": n}} for n, j in parts]       # noqa: E731
    rows = [("Alpha", a(("Neon Coast", ""))),
            ("Beta", a(("Skrillex", " & "), ("Nero", " feat. "), ("Sirah", ""))),
            ("Gamma", a(("DJ Sun", " x "), ("Moon", ""))),
            ("Delta", va)]                                                # one track under the release's own credit
    n = len(toc.audio_tracks)
    tracks = [{"position": i + 1, "title": t, "artist-credit": c, "recording": {"id": f"r{i}", "title": t}}
              for i, (t, c) in enumerate(rows[:n])]
    return {"releases": [{"id": "va-rel", "title": "Club Hits 2024", "date": "2024-02-02", "artist-credit": va,
                          "release-group": {"id": "va-g", "title": "Club Hits 2024", "secondary-types": ["Compilation"]},
                          "media": [{"position": 1, "discs": [{"id": did}], "tracks": tracks}]}]}


def test_various_artists_release_keeps_each_tracks_artist_with_join_phrases():
    toc = small_toc(4)
    r = release_of(va_release(cd_meta.disc_id(toc), toc), toc)
    assert r.artist == "Various Artists" and r.compilation is True
    assert [t.artist for t in r.tracks] == ["Neon Coast", "Skrillex & Nero feat. Sirah", "DJ Sun x Moon", ""]


def test_compilation_flag_and_per_track_artists_reach_the_files(tmp_path):
    toc = small_toc(4)
    r = release_of(va_release(cd_meta.disc_id(toc), toc), toc)
    jobs = [cd_rip.TrackJob(t.number, tm.title, tm.artist) for t, tm in zip(toc.audio_tracks, r.tracks)]
    dev = FakeCdDevice(toc)
    res = cd_rip.rip_disc(dev, toc, r, jobs, tmp_path / "lib", "aiff", encoder=stub_encoder)
    assert len(res.done) == 4
    vals = [tag_writer.read_values(t.path) for t in res.done]
    assert {v["album_artist"] for v in vals} == {"Various Artists"} and all(v["compilation"] for v in vals)
    assert [v["artist"] for v in vals] == ["Neon Coast", "Skrillex & Nero feat. Sirah", "DJ Sun x Moon",
                                           "Various Artists"]
    assert {v["mb_release_id"] for v in vals} == {"va-rel"} and {v["mb_group_id"] for v in vals} == {"va-g"}
    # all four tracks share one folder: Various Artists / Club Hits 2024
    assert len({p.parent for p in (tmp_path / "lib").rglob("*.aiff")}) == 1


def test_a_single_artists_release_is_not_flagged_as_a_compilation(tmp_path):
    toc = small_toc(2)
    r = release_of(brat_jp(cd_meta.disc_id(toc), toc), toc)
    assert r.compilation is False and "compilation" not in cd_rip.track_tags(r, cd_rip.TrackJob(1, "x"), 2)
    assert cd_rip.track_tags(r, cd_rip.TrackJob(1, "x"), 2)["mb_release_id"] == "jp-release"
    blank = cd_meta.blank_release(toc)
    t = cd_rip.track_tags(blank, cd_rip.TrackJob(1, "x"), 2)
    assert "mb_release_id" not in t and "barcode" not in t                 # nothing from MusicBrainz, nothing stored


def test_the_albums_display_artist_still_works_for_a_compilation():
    def song(i, artist, aa=""):
        return Track(id=i, path=f"/m/{i}.aiff", title=f"T{i}", artist=artist, album="Club Hits 2024", album_artist=aa)

    with_aa = [song(1, "Neon Coast", "Various Artists"), song(2, "Skrillex & Nero feat. Sirah", "Various Artists"),
               song(3, "DJ Sun x Moon", "Various Artists")]
    assert cache.album_display_artist(with_aa) == "Various Artists"
    without = [song(1, "Neon Coast"), song(2, "Skrillex & Nero feat. Sirah"), song(3, "DJ Sun x Moon")]
    assert cache.album_display_artist(without) == "Various Artists"
    assert cache.main_artist("Skrillex & Nero feat. Sirah") == "Skrillex"      # per-track display is unchanged
    assert cache.main_artist("DJ Sun x Moon") == "DJ Sun"
    assert tag_writer.is_various("Various Artists") and not tag_writer.is_various("Charli xcx")


# ---- the MusicBrainz ids in the files ---------------------------------------------------------------------------------
IDS = {"mb_release_id": "11111111-2222-3333-4444-555555555555", "mb_group_id": "99999999-8888-7777-6666-000000000000",
       "barcode": "4943674391234"}


@pytest.mark.parametrize("ext", [".mp3", ".m4a", ".flac", ".wav", ".aiff", ".ogg"])
def test_mb_ids_and_barcode_roundtrip_and_clear(tmp_path, ext):
    p = make_file(tmp_path, ext)
    assert tag_writer.write_tags(p, {"title": "T", **IDS}) is True
    v = tag_writer.read_values(p)
    assert (v["mb_release_id"], v["mb_group_id"], v["barcode"]) == tuple(IDS.values()) and v["title"] == "T"
    assert tag_writer.write_tags(p, dict(IDS)) is False                     # nothing differs: not rewritten
    from moum_player.library import cover_fetch

    assert cover_fetch.read_barcode(p) == IDS["barcode"]                     # the cover lookup finds the same barcode
    assert tag_writer.write_tags(p, {"mb_release_id": "", "mb_group_id": "", "barcode": ""}) is True
    v = tag_writer.read_values(p)
    assert (v["mb_release_id"], v["mb_group_id"], v["barcode"]) == ("", "", "") and v["title"] == "T"


def test_mb_ids_are_logged_and_undone_like_any_tag(tmp_path):
    p = make_file(tmp_path, ".flac")
    tag_writer.write_tags(p, {"title": "Old"})
    log = tmp_path / "log" / tag_writer.LOG_NAME
    log.parent.mkdir()
    res = tag_writer.write_files([(p, {"title": "New", **IDS}, None)], log)
    assert res.written == [str(p)] and res.batch
    assert tag_writer.read_values(p)["mb_release_id"] == IDS["mb_release_id"]
    batch = next(b for b in tag_writer.list_batches(log) if b.batch == res.batch)
    assert tag_writer.restore_batch(log, batch).restored == [str(p)]
    v = tag_writer.read_values(p)
    assert v["title"] == "Old" and v["mb_release_id"] == "" and v["barcode"] == ""


# ---- AccurateRip with online lookup off ---------------------------------------------------------------------------------
def test_accuraterip_summary_says_online_lookup_is_off_when_it_is(monkeypatch):
    from moum_player.ui.cd_import_window import CdImportWindow

    class Res:
        ar_state = "unreachable"
        done = []

        def ar_count(self, _s):
            return 0

    assert CdImportWindow.ar_summary(Res(), online=False) == "AccurateRip check skipped: online lookup is off."
    assert CdImportWindow.ar_summary(Res(), online=True) == "AccurateRip could not be reached, so the tracks were not verified."
    assert CdImportWindow.ar_summary(Res()) == "AccurateRip could not be reached, so the tracks were not verified."


# ---- the Import CD window -----------------------------------------------------------------------------------------------
from test_cd_import import build as build_cd, deck, open_window                # noqa: E402,F401  (the deck fixture)


def test_cd_window_shows_katakana_titles_as_given_and_has_no_original_toggle(qtbot, deck, monkeypatch):
    toc = small_toc(4, secs=2)
    f = FakeFetcher(brat_jp(cd_meta.disc_id(toc), toc))
    cd_meta.clear_cache()
    win = build_cd(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, f, monkeypatch)
    assert not hasattr(w, "orig_tog") and not hasattr(w, "original")
    assert (w.f_album.text(), w.f_artist.text()) == ("ブラット", "チャーリー・エックスシーエックス")
    assert [r.title.text() for r in w.rows] == ["360", "クラブ・クラシックス",
                                                "ヴォーグ・ステップ (feat. アリアナ・グランデ)", "ボーナス・トラック"]
    w.close()
    cd_meta.clear_cache()


def test_cd_import_writes_the_titles_as_given(qtbot, deck, monkeypatch):
    toc = small_toc(4, secs=2)
    cd_meta.clear_cache()
    win = build_cd(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, FakeFetcher(brat_jp(cd_meta.disc_id(toc), toc)), monkeypatch)
    w.encoder = stub_encoder
    w.fmt = "wav"
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)   # Start is off while the cover loads
    w.start()
    qtbot.waitUntil(lambda: w.state == "done", timeout=15000)
    import pathlib

    files = sorted(pathlib.Path(win.import_dest()).rglob("*.wav"))
    assert len(files) == 4
    v = [tag_writer.read_values(p) for p in files]
    assert [x["title"] for x in v] == ["360", "クラブ・クラシックス", "ヴォーグ・ステップ (feat. アリアナ・グランデ)",
                                       "ボーナス・トラック"]
    assert {x["album"] for x in v} == {"ブラット"} and {x["album_artist"] for x in v} == {"チャーリー・エックスシーエックス"}
    assert not any(x["compilation"] for x in v) and {x["mb_release_id"] for x in v} == {"jp-release"}
    assert {x["catalog_no"] for x in v} == {"WPCR-18722"} and {x["barcode"] for x in v} == {"4943674391234"}
    w.close()
    cd_meta.clear_cache()


def test_an_old_settings_file_with_original_titles_still_loads(tmp_path):
    import json

    from moum_player.settings import DEFAULTS, Settings

    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"original_titles": False, "online_lookup": False, "volume": 0.5}), encoding="utf-8")
    s = Settings(p)
    assert "original_titles" not in DEFAULTS and "original_titles" not in s.data
    assert s.get("online_lookup") is False and s.get("volume") == 0.5            # the rest is read as before
    s.save()
    assert "original_titles" not in json.loads(p.read_text(encoding="utf-8"))


def test_the_ar_summary_line_in_the_window_when_online_lookup_is_off(qtbot, deck, monkeypatch):
    toc = small_toc(2, secs=2)
    s = __import__("moum_player.settings", fromlist=["Settings"]).Settings()
    s.set("online_lookup", False)
    s.set("cd_import_accuraterip", True)
    win = build_cd(qtbot, FakeBackend(toc), s)
    w = open_window(qtbot, win, FakeFetcher(offline=True), monkeypatch)
    w.encoder = stub_encoder
    w.fmt = "wav"
    qtbot.waitUntil(lambda: w.cover_state != "loading", timeout=5000)   # Start is off while the cover loads
    w.start()
    qtbot.waitUntil(lambda: w.state == "done", timeout=15000)
    assert "AccurateRip check skipped: online lookup is off." in w.status.text()
    assert "could not be reached" not in w.status.text()
    w.close()
