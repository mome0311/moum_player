"""The album lookup when the plain name search does not find the album (found with a real CD library, where most of the
albums are not "brat"): edition / disc suffixes, "V.A.", a misspelt name found by its song titles, the iTunes / Deezer
albums when MusicBrainz has nothing, the confidence of each candidate, and errors that must not look like "not found".
A fake MusicBrainz / iTunes / Deezer only - no network."""
import email.message
import urllib.error

import pytest

from moum_player.library import album_lookup as al
from moum_player.library import lookup_names as ln
from moum_player.library import online_lookup, store_albums
from moum_player.library.online_lookup import OfflineError
from moum_player.ui import online_tools
from test_album_lookup import ENG, MbFake, build, brat_key, ctx_for, library, local_tracks, release, start


# ---- the names --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name,want", [
    ("Random Access Memories - 10th Anniversary Edition", "Random Access Memories"),
    ("Clarity Deluxe Edition", "Clarity"),
    ("Album [Disc 1]", "Album"),
    ("Album (Disc 2) [Limited Edition]", "Album"),
    ("アルバム 初回限定盤B", "アルバム"),
    ("アルバム【通常盤】", "アルバム"),
    ("Ｔｒｕｅ （Limited Edition）", "True"),                      # full-width letters and brackets
    ("Album [ABCD-1234]", "Album"),
    ("Disc 1", "Disc 1"),                                         # nothing is left: the name stays
    ("Actual Life 3 (January 1 - September 9 2022)", "Actual Life 3 (January 1 - September 9 2022)"),
    ("1992-2002", "1992-2002"),
    ("ONE!", "ONE!"),
    ("Stay+", "Stay+"),
    ("Halo - Never Ending", "Halo - Never Ending"),             # "ver" inside a word is not an edition
    ("X (Forever Young)", "X (Forever Young)"),
    ("Album (Live 2019)", "Album (Live 2019)"),
    ("Unlimited Love", "Unlimited Love"),
    ("Conversion", "Conversion"),
])
def test_strip_edition(name, want):
    assert ln.strip_edition(name) == want


def test_artist_variants_and_various_artists_aliases():
    assert ln.artist_variants("V.A.") == ["Various Artists", None]
    assert ln.artist_variants("オムニバス") == ["Various Artists", None]
    assert ln.artist_variants("") == [None]
    assert ln.artist_variants("Skrillex feat. Sirah") == ["Skrillex feat. Sirah", "Skrillex", None]
    assert ln.artist_variants("Earth, Wind & Fire") == ["Earth, Wind & Fire", None]     # a band name is not split
    assert ln.lead_artist("キャラ（CV.声優）") == "キャラ"
    assert ln.name_variants("Xy (Deluxe Edition)") == ["Xy (Deluxe Edition)", "Xy"]
    assert ln.name_variants("ONE!") == ["ONE!"]


# ---- a scriptable fake -------------------------------------------------------------------------------------------------
class Net(MbFake):
    """MbFake plus scripted searches: `search(query) -> [release ids]` (None = every release), recordings by title,
    and the stores' answers by URL."""

    def __init__(self, releases=None, search=None, recordings=None, itunes=None, deezer=None, fail_search=False,
                 fail_full=()):
        super().__init__(releases if releases is not None else [])
        self.search = search or (lambda q: [])
        self.recordings = recordings or {}
        self.itunes, self.deezer = itunes or {}, deezer or {}
        self.fail_search, self.fail_full = fail_search, set(fail_full)

    def get_json(self, url, params=None):
        params = dict(params or {})
        if "musicbrainz.org/ws/2/recording" in url:
            self.log.append((url, params))
            title = params["query"].split('"')[1]
            return {"recordings": [{"score": 100, "releases": [{"id": i, "media": [{"track-count": n}]} for i, n in
                                                                self.recordings.get(title, [])]}]}
        if "itunes.apple.com" in url or "deezer.com" in url:
            self.log.append((url, params))
            table = self.itunes if "itunes" in url else self.deezer
            key = (url.rsplit("/", 1)[-1], params.get("id") or params.get("q") or params.get("term") or "")
            for (u, k), data in table.items():
                if u == url.rsplit("/", 1)[-1] and (k == "*" or k == key[1]):
                    return data
            raise LookupError(url)
        if "musicbrainz.org/ws/2/release/" in url and "query" in params and not params["query"].startswith("rgid:"):
            self.log.append((url, params))
            if self.fail_search:
                raise OfflineError("503 Service Temporarily Unavailable")
            ids = self.search(params["query"])
            return {"releases": [{"id": i, "score": 100, "title": self.releases[i]["title"],
                                  "release-group": {"id": self.releases[i]["release-group"]["id"]},
                                  "media": [{"track-count": len(m["tracks"])} for m in self.releases[i]["media"]]}
                                 for i in ids]}
        if url.rsplit("/", 1)[-1] in self.fail_full:
            self.log.append((url, params))
            raise OfflineError("503 Service Temporarily Unavailable")
        return super().get_json(url, params)


def rel_en(mbid="en", title="brat", n=4, **kw):
    return release(mbid, title=title, group_title=title, n=n, katakana=False, **kw)


def english(name="brat", artist="Charli xcx", n=4):
    return al.make_context("k", name, artist, local_tracks(n, album=name, artist=artist, titles=ENG), read=lambda p: {})


# ---- query forms -------------------------------------------------------------------------------------------------------
def test_an_edition_suffix_does_not_stop_the_search_and_the_candidate_is_medium_confidence():
    net = Net([rel_en()], search=lambda q: ["en"] if 'release:"brat"' in q and "Anniversary" not in q else [])
    notes = al.LookupNotes()
    got = al.find_candidates(english("brat - 10th Anniversary Edition"), net, notes=notes)
    assert [c.release.mbid for c in got] == ["en"] and got[0].confidence == "medium" and got[0].via == "name"      # the name matches only once the edition is stripped
    qs = [q for k, q in notes.queries]
    assert qs[0].startswith('release:"brat \\- 10th Anniversary Edition"') and any(q == 'release:"brat" AND artist:"Charli xcx"' for q in qs)
    assert not notes.errors and notes.stores_searched is False


def test_va_is_searched_as_various_artists_never_as_an_artist_called_va():
    net = Net([rel_en()], search=lambda q: [])
    al.find_candidates(english("Some Compilation", "V.A."), net, stores=False)
    qs = [p["query"] for _u, p in net.log if "query" in p and p["query"].startswith("release:")]
    assert any('artist:"Various Artists"' in q for q in qs)
    assert not any('V.A.' in q for q in qs)
    assert any(" AND artist:" not in q and q.startswith('release:"Some Compilation"') for q in qs)   # and without an artist


def test_the_artist_is_dropped_and_lucene_characters_are_escaped():
    net = Net([rel_en(title="Brat: The Remixes")], search=lambda q: ["en"] if "AND artist" not in q else [])
    got = al.find_candidates(english("Brat: The Remixes", "チャーリー"), net, stores=False)
    assert got and 'release:"Brat\\: The Remixes"' in net.searches()[0]


def test_a_loose_search_by_the_words_of_a_name_with_a_typo_like_part():
    net = Net([rel_en(title="Back to the Future Part II")], search=lambda q: ["en"] if q.startswith("release:(") else [])
    notes = al.LookupNotes()
    got = al.find_candidates(english("Back to the Future, Part: Original Motion Picture Soundtrack", "V.A."), net, notes=notes,
                             stores=False)
    assert [c.via for c in got] == ["name-loose"] and any(k == "name-loose" for k, _q in notes.queries)


# ---- more than one disc ------------------------------------------------------------------------------------------------
def test_an_album_that_is_one_disc_of_a_double_release_counts_as_the_same_size():
    two = rel_en(n=4)
    two["media"].append({"position": 2, "format": "CD", "tracks": [dict(t, position=t["position"], number=t["number"])
                                                                   for t in two["media"][0]["tracks"]]})
    from moum_player.library import cd_meta

    rel = cd_meta.parse_full_release(two)
    assert rel.disc_tracks == [4, 4] and al.count_fit(english(), rel) == 0.85
    assert al.count_fit(english(n=3), rel) < 0.5


# ---- found by the song titles ------------------------------------------------------------------------------------------
def test_an_album_with_another_name_is_found_by_its_song_titles():
    net = Net([rel_en("by-songs", title="Completely Different Title")], search=lambda q: [],
              recordings={"Club classics": [("by-songs", 4)], "Vogue step": [("by-songs", 4)],
                          "ボーナス・トラック": [("by-songs", 4), ("other", 20)]})
    notes = al.LookupNotes()
    got = al.find_candidates(english("Nothing like it"), net, notes=notes, stores=False)
    assert [(c.release.mbid, c.via) for c in got] == [("by-songs", "tracks")]
    assert got[0].confidence == "medium"                          # the same count and lengths, but not the same name
    assert [k for k, _q in notes.queries].count("musicbrainz-recording") == 3
    # a release that only one of the three songs belongs to is not offered
    net2 = Net([rel_en("x")], recordings={"Club classics": [("x", 4)]})
    assert al.find_candidates(english("Nothing like it"), net2, stores=False) == []


# ---- the stores ---------------------------------------------------------------------------------------------------------
ITUNES_COLL = {"wrapperType": "collection", "collectionId": 77, "collectionName": "brat (Deluxe)", "artistName": "Charli xcx",
               "releaseDate": "2024-06-07T07:00:00Z", "primaryGenreName": "Pop", "trackCount": 4}


def itunes_tracks():
    return [dict(ITUNES_COLL)] + [{"wrapperType": "track", "trackName": n, "trackNumber": i + 1, "discNumber": 1,
                                   "trackTimeMillis": 1000, "artistName": "Charli xcx"} for i, n in enumerate(ENG)]


def store_net(**kw):
    return Net([], search=lambda q: [],
               itunes={("search", "*"): {"results": [ITUNES_COLL, dict(ITUNES_COLL, collectionId=5, collectionName="Other")]},
                       ("lookup", "*"): {"results": itunes_tracks()}}, **kw)


def test_itunes_album_is_offered_when_musicbrainz_has_nothing_and_goes_through_the_normal_diff_and_apply():
    net = store_net()
    notes = al.LookupNotes()
    got = al.find_candidates(english("brat - Deluxe"), net, notes=notes)
    assert len(got) == 1 and notes.stores_searched
    c = got[0]
    assert (c.source, c.via, c.confidence) == ("itunes", "store", "high") and c.release.mbid == ""
    assert c.release.format == "iTunes" and c.release.year == 2024 and c.release.genre == "Pop"
    ctx = english("brat - Deluxe")
    d = al.build_diff(ctx, c.release)
    by = {f.key: f for f in d.album}
    assert by["album"].proposed == "brat (Deluxe)" and by["year"].proposed == 2024 and by["genre"].proposed == "Pop"
    assert [x.mb.number for x in d.tracks] == [1, 2, 3, 4]
    assert any(f.key == "track_no" for td in d.tracks for f in td.fields)
    changes = al.plan_changes(d)
    assert changes and all("mb_release_id" not in ch.file_values and "mb_group_id" not in ch.file_values for ch in changes)
    assert all(ch.override_form.get("year") == 2024 for ch in changes)


def test_deezer_album_gives_the_label_and_the_barcode():
    deezer = {("album", "*"): {"data": [{"id": 9, "title": "brat", "artist": {"name": "Charli xcx"}}]},
              ("9", "*"): {"id": 9, "title": "brat", "label": "Atlantic", "release_date": "2024-06-07", "nb_tracks": 4,
                           "upc": "075678633478", "artist": {"name": "Charli xcx"},
                           "genres": {"data": [{"name": "Electro"}]},
                           "tracks": {"data": [{"title": n, "duration": 1, "track_position": i + 1, "disk_number": 1,
                                                "artist": {"name": "Charli xcx"}} for i, n in enumerate(ENG)]}}}
    net = Net([], deezer=deezer)
    got = al.find_candidates(english(), net)
    assert [(c.source, c.release.label, c.release.barcode, c.release.genre) for c in got] == \
        [("deezer", "Atlantic", "075678633478", "Electro")]


def test_a_store_album_that_is_only_a_possibility_is_dropped_with_its_reason():
    coll = dict(ITUNES_COLL, collectionName="brat", trackCount=20)
    tracks = [coll] + [{"wrapperType": "track", "trackName": f"T{i}", "trackNumber": i + 1, "discNumber": 1,
                        "trackTimeMillis": 200000} for i in range(20)]
    net = Net([], itunes={("search", "*"): {"results": [coll]}, ("lookup", "*"): {"results": tracks}})
    notes = al.LookupNotes()
    assert al.find_candidates(english(), net, notes=notes) == []
    assert notes.dropped and "not a close match" in notes.dropped[0][1]


def test_stores_are_not_asked_when_musicbrainz_is_sure():
    net = Net([rel_en()], search=lambda q: ["en"])
    got = al.find_candidates(english(), net)
    assert got[0].confidence == "high" and not [u for u, _p in net.log if "itunes" in u or "deezer" in u]
    assert not [u for u, _p in net.log if "recording" in u]


# ---- confidence ---------------------------------------------------------------------------------------------------------
def test_confidence_is_from_what_can_be_checked_not_from_the_search_score():
    from moum_player.library import cd_meta

    def cand(rel, **kw):
        c = al.Candidate(cd_meta.parse_full_release(rel), search_score=100, **kw)
        c.matched = sum(1 for _l, m in al.match_tracks(english().tracks, c.release.tracks) if m is not None)
        return c
    ctx = english()
    assert al.confidence(ctx, cand(rel_en())) == "high"
    assert al.confidence(ctx, cand(rel_en(title="Other Name"))) == "medium"                  # same count + lengths
    assert al.confidence(ctx, cand(rel_en(title="Other Name", length_ms=90000))) == "low"      # lengths do not fit
    assert al.confidence(ctx, cand(rel_en(n=12))) == "medium"                                # the album is a part of it
    assert al.confidence(ctx, cand(rel_en(n=12, title="Other"))) == "low"                    # another name, 12 tracks
    assert al.confidence(ctx, cand(rel_en(n=12, title="Other"), exact=True)) == "high"        # the id in the files
    assert al.confidence(english("brat - Deluxe Edition"), cand(rel_en())) == "medium"        # edition ignored, but not identical


def test_candidates_are_ordered_by_confidence_then_score():
    net = Net([rel_en("low", title="Other", n=12), rel_en("good", n=4)], search=lambda q: ["low", "good"])
    got = al.find_candidates(english(), net)
    assert [(c.release.mbid, c.confidence) for c in got] == [("good", "high"), ("low", "low")]


# ---- errors are errors ---------------------------------------------------------------------------------------------------
def test_a_503_on_the_search_is_raised_not_reported_as_nothing_found():
    net = Net([rel_en()], fail_search=True)
    notes = al.LookupNotes()
    with pytest.raises(OfflineError, match="503"):
        al.find_candidates(english(), net, notes=notes)
    assert notes.errors and len(net.searches()) == 1                  # asking stopped at the first failure


def test_a_failed_request_after_a_find_keeps_what_was_found_and_is_marked_partial():
    net = Net([rel_en("a"), rel_en("b")], search=lambda q: ["a", "b"], fail_full=["b"])
    notes = al.LookupNotes()
    got = al.find_candidates(english(), net, notes=notes)
    assert [c.release.mbid for c in got] == ["a"] and notes.partial and "503" in notes.errors[0]


def test_stores_that_cannot_be_reached_are_an_error_when_nothing_is_found():
    class Down(Net):
        def get_json(self, url, params=None):
            if "itunes" in url or "deezer" in url:
                raise OfflineError("timed out")
            return super().get_json(url, params)
    with pytest.raises(OfflineError):
        al.find_candidates(english(), Down([]))


def test_the_fetcher_waits_and_asks_again_after_a_503_and_honours_retry_after(monkeypatch):
    sleeps, calls = [], []

    class Resp:
        def __init__(self, data): self.data = data
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n=-1): return self.data
        def geturl(self): return "https://example.org/x"

    def urlopen(req, timeout=0, context=None):
        calls.append(1)
        if len(calls) < 3:
            h = email.message.Message()
            if len(calls) == 2:
                h["Retry-After"] = "7"
            raise urllib.error.HTTPError(req.full_url, 503, "Service Temporarily Unavailable", h, None)
        return Resp(b'{"ok": 1}')
    monkeypatch.setattr(online_lookup, "_urlopen", urlopen)
    monkeypatch.setattr(online_lookup, "_sleep", lambda s, cancel=None: sleeps.append(s))
    f = online_lookup.Fetcher()
    assert f.get_json("https://example.org/x") == {"ok": 1}
    assert len(calls) == 3 and sleeps[:2] == [2.0, 7.0]
    calls.clear()
    monkeypatch.setattr(online_lookup, "_urlopen", lambda *a, **k: (_ for _ in ()).throw(
        urllib.error.HTTPError("https://example.org/x", 503, "Service Temporarily Unavailable", email.message.Message(), None)))
    with pytest.raises(OfflineError, match="503"):
        f.get_json("https://example.org/x")


# ---- the window ----------------------------------------------------------------------------------------------------------
def test_an_error_shows_try_again_and_is_not_no_release_found(qtbot, tmp_path, deck_db_path, monkeypatch):
    library(tmp_path, deck_db_path)
    win = build(qtbot)
    monkeypatch.setattr(online_tools, "FETCHER", lambda: Net([rel_en()], fail_search=True))
    panel = start(win)
    text = panel.bar.status.text()
    assert "No release found" not in text and "busy" in text.lower() and "503" not in text
    assert panel.bar.btn.text() == "Try again" and not panel.busy() and panel.cands == []
    monkeypatch.setattr(online_tools, "FETCHER", lambda: Net([rel_en(title="ブラット")], search=lambda q: ["en"]))
    panel.search_requested.emit(panel.index)                          # the same button: try again
    online_tools.wait(win)
    assert panel.bar.btn.text() != "Try again" and panel.cands


def test_a_low_confidence_best_match_is_not_chosen_for_you(qtbot, tmp_path, deck_db_path, monkeypatch):
    library(tmp_path, deck_db_path)
    win = build(qtbot)
    wrong = release("wrong", title="Something Else", group_title="Something Else", n=12, katakana=False)
    monkeypatch.setattr(online_tools, "FETCHER", lambda: Net([wrong], search=lambda q: ["wrong"]))
    panel = start(win)
    assert [c.confidence for c in panel.cands] == ["low"]
    assert panel.chosen() == -1 and panel.diff is None and not panel.apply_btn.isEnabled()
    assert "No close match" in panel.bar.status.text()
    assert "Low confidence" in panel.rows[0].tag and not panel.rows[0].tag.startswith("Best match")
    panel.rows[0].click()                                             # the user can still look at it
    assert panel.diff is not None


def test_a_store_candidate_is_marked_and_the_japanese_card_says_so(qtbot, tmp_path, deck_db_path, monkeypatch):
    library(tmp_path, deck_db_path)
    win = build(qtbot)
    coll = dict(ITUNES_COLL, collectionName="ブラット", artistName="チャーリー・エックスシーエックス")
    rows = [coll] + [{"wrapperType": "track", "trackName": n, "trackNumber": i + 1, "discNumber": 1, "trackTimeMillis": 1000}
                     for i, n in enumerate(["360", "クラブ・クラシックス", "ヴォーグ・ステップ", "ボーナス・トラック"])]
    net = Net([], itunes={("search", "*"): {"results": [coll]}, ("lookup", "*"): {"results": rows}})
    monkeypatch.setattr(online_tools, "FETCHER", lambda: net)
    win.set_language("ja")
    panel = start(win)
    assert [(c.source, c.confidence) for c in panel.cands] == [("itunes", "high")]
    row = panel.rows[0]
    assert "iTunes のデータ" in row.extra and "一致度 高" in row.tag and panel.chosen() == 0 and panel.apply_btn.isEnabled()
    assert store_albums.FORMAT_NAMES["itunes"] in row.facts


def test_the_same_name_by_another_artist_is_low_confidence_and_not_chosen_for_you():
    other = rel_en("o", title="brat")
    other["artist-credit"] = [{"name": "Someone Else", "joinphrase": "", "artist": {"name": "Someone Else"}}]
    for t in other["media"][0]["tracks"]:
        t["artist-credit"] = other["artist-credit"]
    net = Net([other], search=lambda q: ["o"] if "AND artist" not in q else [])
    got = al.find_candidates(english(), net, stores=False)
    assert [c.confidence for c in got] == ["low"]


def test_what_is_sent_to_the_stores_is_the_album_and_artist_only():
    net = store_net()
    al.find_candidates(english("brat - Deluxe"), net)
    sent = [p for u, p in net.log if "itunes" in u and "search" in u]
    assert sent and all(p["term"] == "Charli xcx brat" for p in sent)
    assert not any("Club classics" in str(p) or "/m/" in str(p) for _u, p in net.log if "itunes" in _u or "deezer" in _u)


def test_the_loose_search_query_text():
    ctx = english("Back to the Future, Part: Original Motion Picture Soundtrack", "V.A.")
    q = [q for k, q in al._release_queries(ctx) if k == "name-loose"]
    assert q and q[0].startswith('release:("soundtrack" AND ')


def test_an_artist_in_another_script_is_not_judged_by_letters():
    rel = rel_en("k", title="brat")
    rel["artist-credit"] = [{"name": "아이유", "joinphrase": "", "artist": {"name": "아이유"}}]
    net = Net([rel], search=lambda q: ["k"])
    got = al.find_candidates(english("brat", "IU"), net, stores=False)
    assert got and got[0].confidence == "high"


# ---- Stop ends the retry waits; another version is not the same album --------------------------------------------------
def _busy_fetcher(monkeypatch, retry_after="15"):
    class Slow(online_lookup.Fetcher):
        def _wait_turn(self, url):
            pass

    def urlopen(req, timeout=0, context=None):
        h = email.message.Message()
        h["Retry-After"] = retry_after
        raise urllib.error.HTTPError(req.full_url, 503, "Service Temporarily Unavailable", h, None)
    monkeypatch.setattr(online_lookup, "_urlopen", urlopen)
    return Slow()


def test_stop_ends_a_retry_wait_within_a_fraction_of_a_second(monkeypatch):
    import threading
    import time

    f = _busy_fetcher(monkeypatch)
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    t0 = time.monotonic()
    with pytest.raises(OfflineError, match="stopped"):
        f.get_json("https://example.org/x", None, cancel=stop.is_set)
    assert time.monotonic() - t0 < 1.0
    stop.set()
    t0 = time.monotonic()
    with pytest.raises(OfflineError, match="stopped"):                # already stopped: no request at all
        f.get_json("https://example.org/x", None, cancel=stop.is_set)
    assert time.monotonic() - t0 < 0.5


def test_a_stopped_lookup_returns_quickly_and_is_not_an_error(monkeypatch):
    import threading
    import time

    f = _busy_fetcher(monkeypatch)
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    t0 = time.monotonic()
    notes = al.LookupNotes()
    assert al.find_candidates(english(), f, cancel=stop.is_set, notes=notes) == []
    assert time.monotonic() - t0 < 1.5 and notes.errors == []


def test_stop_in_the_window_frees_the_job_so_try_again_works(qtbot, tmp_path, deck_db_path, monkeypatch):
    import time

    library(tmp_path, deck_db_path)
    win = build(qtbot)
    f = _busy_fetcher(monkeypatch)
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    panel = win.open_album_lookup([brat_key(win)])
    qtbot.waitUntil(lambda: getattr(win, "_online_job", None) is not None, timeout=2000)
    time.sleep(0.3)
    panel.stop_requested.emit()
    t0 = time.monotonic()
    qtbot.waitUntil(lambda: getattr(win, "_online_job", None) is None, timeout=3000)
    assert time.monotonic() - t0 < 1.5 and not panel.busy()
    assert "503" not in panel.bar.status.text() or "Stopped" in panel.bar.status.text()


@pytest.mark.parametrize("suffix", ["Instrumental Version", "Karaoke Version", "English Version", "Acoustic Version",
                                    "Instrumental Ver."])
def test_another_version_is_not_the_same_album(suffix):
    assert ln.strip_edition(f"brat ({suffix})") == f"brat ({suffix})"
    rel = rel_en(title="brat")
    from moum_player.library import cd_meta

    c = al.Candidate(cd_meta.parse_full_release(rel), search_score=100)
    ctx = english(f"brat ({suffix})")
    c.matched = len(ctx.tracks)
    assert al.confidence(ctx, c) != "high"


def test_a_stripped_edition_is_medium_not_high_and_a_named_edition_version_is_still_stripped():
    from moum_player.library import cd_meta

    c = al.Candidate(cd_meta.parse_full_release(rel_en(title="brat")), search_score=100)
    c.matched = 4
    assert al.confidence(english("brat (Deluxe Version)"), c) == "medium"
    assert al.confidence(english("brat"), c) == "high"
    assert ln.strip_edition("Xy (Deluxe Version)") == "Xy" and ln.strip_edition("Xy - Japan Version") == "Xy"


def test_stop_also_ends_the_store_titles_step(monkeypatch):
    import threading
    import time
    from moum_player.library import cd_meta

    f = _busy_fetcher(monkeypatch)
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    c = al.Candidate(cd_meta.parse_full_release(rel_en()))
    assert c.release.barcode
    t0 = time.monotonic()
    al.attach_stores([c], f, cancel=stop.is_set)
    assert time.monotonic() - t0 < 1.5 and c.stores == []
