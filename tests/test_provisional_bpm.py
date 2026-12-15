"""Provisional BPM / key: player.db v3, BPM / key tags, the rough BPM analysis, and the display rule
(moum deck's analysis wins; the player's value shows fainter, also without deck's database). The
ADDED column. tmp data only."""
import sqlite3

import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication

from moum_player.library import bpm_estimate
from moum_player.library import models as lm
from moum_player.library.player_db import LibRow, PlayerDB
from moum_player.library.tags import read_file_tags
from p2_helpers import make_song
from synth import make_deck_db
from test_p2_ui import build
from moum_player.library.player_db import SCHEMA_VERSION as P_VERSION  # the newest (11 since U-9)


def click_track(path, bpm=128.0, seconds=40.0, rate=22050):
    """A kick-like click on every beat."""
    n = int(seconds * rate)
    x = np.zeros(n, dtype=np.float32)
    step = 60.0 / bpm * rate
    burst = (np.exp(-np.arange(800) / 120.0) * np.sin(np.arange(800) * 0.25)).astype(np.float32)
    i = 0.0
    while int(i) + 800 < n:
        x[int(i):int(i) + 800] += burst
        i += step
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), x * 0.8, rate)
    return path


def test_estimate_tempo_finds_the_beat(tmp_path):
    f = click_track(tmp_path / "click.wav", 128.0)
    bpm = bpm_estimate.analyze_file(str(f), 40.0)
    assert bpm is not None and abs(bpm - 128.0) < 2.0
    assert bpm_estimate.estimate_tempo(np.zeros(100)) is None
    assert bpm_estimate.analyze_file(str(tmp_path / "nope.wav")) is None


def test_player_db_v3_keeps_bpm_over_rescan(tmp_path):
    db = PlayerDB(tmp_path / "player.db")
    r = LibRow(path=str(tmp_path / "a.flac"), title="A", bpm=None)
    db.add_library([r])
    added = db.library_rows()[0].added_at
    assert db.set_library_values({r.key: {"bpm": 124.0, "musical_key": "8A", "bpm_origin": "analysis",
                                          "added_at": "2001-01-01T00:00:00"}}) == 1    # added_at is not writable
    # a rescan / re-import (no BPM in the tag) keeps the value and the added date
    db.add_library([LibRow(path=r.path, title="A2")])
    row = db.library_rows()[0]
    assert (row.title, row.bpm, row.musical_key, row.bpm_origin, row.added_at) == (
        "A2", 124.0, "8A", "analysis", added)
    assert int(db.conn.execute("PRAGMA user_version").fetchone()[0]) == P_VERSION


def test_player_db_migrates_v2(tmp_path):
    p = tmp_path / "player.db"
    db = PlayerDB(p)
    db.add_library([LibRow(path=str(tmp_path / "old.flac"), title="Old")])
    db.conn.execute("PRAGMA user_version=2")
    db.close()
    c = sqlite3.connect(p)          # a version-2 file: no bpm columns yet
    c.execute("CREATE TABLE library_v2 AS SELECT id, path_key, path, title, artist, album, album_artist, genre, year, "
              "track_number, disc_number, duration, file_format, size, mtime, origin, mode, missing, added_at, "
              "scanned_at FROM library")
    c.execute("DROP TABLE library")
    c.execute("ALTER TABLE library_v2 RENAME TO library")
    c.execute("ALTER TABLE sources DROP COLUMN icon")         # added in version 8
    c.execute("ALTER TABLE tracks DROP COLUMN disc_number")   # added in version 9
    c.execute("ALTER TABLE tracks DROP COLUMN disc_total")
    c.execute("ALTER TABLE tracks DROP COLUMN added_at")      # added in version 4
    for col in ("purchase_date", "price", "currency", "label", "catalog_no"):   # added in version 5
        c.execute(f"ALTER TABLE tracks DROP COLUMN {col}")
    c.commit()
    c.close()
    db = PlayerDB(p)
    rows = db.library_rows()
    assert [r.title for r in rows] == ["Old"] and rows[0].bpm is None and not db.read_only


def test_bpm_key_tags(tmp_path):
    import mutagen.flac

    f = make_song(tmp_path / "t.flac", "T", "A", "Al")
    m = mutagen.flac.FLAC(f)
    m["bpm"], m["initialkey"] = "126", "4A"
    m.save()
    t = read_file_tags(f)
    assert (t.bpm, t.key) == (126.0, "4A")


def test_deck_value_wins(qtbot, tmp_path, deck_db_path):
    f = make_song(tmp_path / "m" / "a.flac", "A", "X", "Y")
    g = make_song(tmp_path / "m" / "b.flac", "B", "X", "Y")
    make_deck_db(deck_db_path, [
        {"rel_path": str(f), "title": "A", "artist": "X", "album": "Y", "duration_sec": 1.0, "bpm": 140.0,
         "musical_key": "1A", "file_format": "flac"},
        {"rel_path": str(g), "title": "B", "artist": "X", "album": "Y", "duration_sec": 1.0, "file_format": "flac"}])
    win = build(qtbot)
    win.settings.set("analyze_bpm", False)
    win.pdb.add_library([LibRow(path=str(f), title="A", bpm=100.0, musical_key="5A", bpm_origin="tag"),
                         LibRow(path=str(g), title="B", bpm=110.0, musical_key="6A", bpm_origin="analysis")])
    win._own_changed()
    by = {t.title: t for t in win.cache.tracks}
    assert len(win.cache.tracks) == 2                               # one row per file
    assert (by["A"].bpm, by["A"].key, by["A"].bpm_prov) == (140.0, "1A", False)   # deck analysed it
    assert (by["B"].bpm, by["B"].key, by["B"].bpm_prov) == (110.0, "6A", True)    # deck has not


def test_analysis_job(qtbot, tmp_path):
    f = click_track(tmp_path / "m" / "c.wav", 120.0)
    win = build(qtbot)
    win.pdb.add_library([LibRow(path=str(f), title="Click", duration=40.0)])
    win._own_changed()
    job = win.analyze_bpm()
    assert job is not None
    job.thread.join(30)
    QApplication.processEvents()
    QApplication.processEvents()
    r = win.pdb.library_rows()[0]
    assert r.bpm_origin == "analysis" and r.bpm is not None and abs(r.bpm - 120.0) < 2.0
    assert win.analyze_bpm() is None                                # analysed once only


def test_added_column_and_settings_row(qtbot, tmp_path):
    from moum_player.ui.song_list import added_date

    assert added_date("2024-05-06T07:08:09") == "2024-05-06"
    assert added_date("2024/5/6") == "2024-05-06" and added_date("") == ""
    win = build(qtbot)
    assert win.cols.get("added", True) and "added" in [c[0] for c in win.songs_pane.columns()]
    names = [a.text().split("\t")[0] for a in win.menubar.menus["File"].actions() if not a.isSeparator()]
    assert [n for n in names if n.startswith("Import")] == ["Import iTunes library…", "Import CD…"]


def test_provisional_values_show_without_deck(qtbot, tmp_path):
    """No deck DB: the player's provisional BPM / key show (fainter), marked (provisional) in Edit."""
    f = make_song(tmp_path / "m" / "a.flac", "Song A", "Art", "Alb")
    win = build(qtbot)
    win.settings.set("analyze_bpm", False)
    win.pdb.add_library([LibRow(path=str(f), title="Song A", artist="Art", album="Alb", duration=1.0,
                                bpm=122.0, musical_key="9B", bpm_origin="tag")])
    win._own_changed()
    t = next(t for t in win.cache.tracks if t.title == "Song A")
    assert (t.bpm, t.key, t.bpm_prov, t.key_prov) == (122.0, "9B", True, True)
    assert win._db_state == lm.MISSING and win._deck_text(t).startswith("122 BPM · 9B")
