"""Purchase date / price / label / catalog number: player.db (schema 5), the display rule (the player's
value wins, the file's label / catalog tags are the default), the edit dialog (song, several songs,
album), the song list columns, sort and search. Offscreen Qt, tmp data only."""
import hashlib

import pytest

from moum_player.library import overrides
from moum_player.library.models import Track
from moum_player.library.overrides import format_price, parse_date, parse_price
from moum_player.library.player_db import Override, PlayerDB, path_key
from moum_player.library.tags import read_file_tags
from synth import write_audio
from test_ui_u2 import build, lib, search, track  # noqa: F401  (fixture)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_price_and_date_parsing():
    assert parse_price("¥1,500") == (1500.0, "JPY") and parse_price("1500") == (1500.0, None)
    assert parse_price("$9.99") == (9.99, "USD") and parse_price("12 eur") == (12.0, "EUR")
    assert parse_price("800円") == (800.0, "JPY") and parse_price("") == (None, None)
    with pytest.raises(ValueError):
        parse_price("cheap")
    assert format_price(1500, "") == "¥1,500" and format_price(9.99, "USD") == "$9.99"
    assert format_price(3.5, "GBP") == "£3.50" and format_price(None) == ""
    assert parse_date("2024/3/5") == "2024-03-05" and parse_date("20240305") == "2024-03-05"
    assert parse_date("") == ""
    for bad in ("2024-13-01", "yesterday"):
        with pytest.raises(ValueError):
            parse_date(bad)


def test_player_db_round_trip_and_display_rule():
    db = PlayerDB()
    db.save_overrides([Override(path="C:/a.flac", purchase_date="2024-03-05", price=9.99, currency="USD",
                                label="Ninja Tune", catalog_no="ZEN12345")])
    db.close()
    db = PlayerDB()
    o = db.load_overrides()[path_key("C:/a.flac")]
    assert (o.purchase_date, o.price, o.currency, o.label, o.catalog_no) == (
        "2024-03-05", 9.99, "USD", "Ninja Tune", "ZEN12345")
    assert not Override(path="x", price=1.0).is_empty() and Override(path="x").is_empty()
    t = Track(id=1, path="C:/a.flac", tag_label="Tag Label", label="Tag Label", tag_catalog_no="T-1",
              catalog_no="T-1")
    overrides.apply([t], {path_key("C:/a.flac"): o})
    assert (t.label, t.catalog_no, t.price, t.currency, t.purchase_date) == (
        "Ninja Tune", "ZEN12345", 9.99, "USD", "2024-03-05")
    overrides.apply([t], {})                                     # override gone: the file's tags again
    assert (t.label, t.catalog_no, t.price, t.purchase_date) == ("Tag Label", "T-1", None, "")
    # an edit equal to the file's tag is not an override; the price without a currency is ¥
    o2 = overrides.override_for(t, None, {"label": "Tag Label", "catalog_no": "", "price": 1500.0,
                                          "currency": "JPY", "purchase_date": ""})
    assert o2.label is None and o2.catalog_no == "" and o2.price == 1500.0 and o2.currency is None
    db.close()


def test_label_and_catalog_tags_are_read(tmp_path):
    import mutagen.flac

    f = write_audio(tmp_path / "a.flac", 8000, 8000, value=0.05)
    m = mutagen.flac.FLAC(f)
    m["label"] = "Warp Records"
    m["catalognumber"] = "WARP123"
    m.save()
    t = read_file_tags(str(f))
    assert (t.label, t.catalog_no) == ("Warp Records", "WARP123")


def test_edit_dialog_columns_sort_and_search(qtbot, lib, deck_db_path):
    deck_before = sha(deck_db_path)
    win = build(qtbot)
    t = track(win, "Song 1")
    win.edit_track(t)
    p = win.overlay.panel
    for k in ("label", "catalog_no", "purchase_date", "price"):
        assert k in p.fields
    p.fields["label"].setText("Ninja Tune")
    p.fields["catalog_no"].setText("ZEN-001")
    p.fields["purchase_date"].setText("2024/3/5")
    p.fields["price"].setText("$9.99")
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert win.overlay is None
    assert (t.label, t.catalog_no, t.purchase_date, t.price, t.currency) == (
        "Ninja Tune", "ZEN-001", "2024-03-05", 9.99, "USD")
    row = PlayerDB().load_overrides()[path_key(t.path)]
    assert (row.label, row.price, row.currency, row.title) == ("Ninja Tune", 9.99, "USD", None)

    # a bad date is refused (nothing saved), the field is marked
    win.edit_track(track(win, "Song 2"))
    p = win.overlay.panel
    p.fields["purchase_date"].setText("someday")
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert win.overlay is not None and p.fields["purchase_date"].property("invalid") is True
    win.close_overlay()

    # album edit: the price typed is set on every song of the album, other purchase fields left alone
    win.edit_album("first album")
    p = win.overlay.panel
    assert p.fields["label"].placeholderText() == "Mixed"        # Song 1 has one, the others do not
    p.fields["price"].setText("1500")
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    first = [x for x in win.cache.tracks if x.album == "First Album"]
    assert all(x.price == 1500.0 and (x.currency or "JPY") == "JPY" for x in first)
    assert track(win, "Song 1").label == "Ninja Tune"              # untouched by the album edit

    # columns, sort, search
    for k in ("label", "cat", "bought", "price"):
        win.set_column(k, True)
    win.set_view("songs")
    win.page.songs.header.click_column("label")
    assert win.songs_pane.tmodel.tracks[0].title == "Song 1"      # the only song with a label; unset last
    win.grab()
    search(win, "zen-001")
    assert [x.title for x in win.songs_pane.tmodel.tracks] == ["Song 1"]
    assert sha(deck_db_path) == deck_before                      # deck's DB never written


def test_source_header_shows_total_spent(qtbot, lib):
    win = build(qtbot)
    for title, price in (("Song 1", 1500.0), ("Song 2", 500.0)):
        t = track(win, title)
        win.edit_track(t)
        p = win.overlay.panel
        p.chips["bandcamp"].click()
        p.fields["price"].setText(str(int(price)))
        p.save_btn.click()
        win.wait_jobs()                     # the tags are written behind a progress panel
    win.open_source("bandcamp")
    assert "¥2,000" in win.page.heading.lines()[1]
