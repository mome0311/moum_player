"""P2 speed: importing 10,000 files (scan: find + tags + duplicate check; Keep in place; Copy and organise)
and the window with 20,000 deck songs + 10,000 of the player's own. Synthetic files in tmp_path (tiny
WAVs with RIFF INFO tags, written directly - no encoder). Timings are printed (run with -s) and asserted
against generous limits, so a slow machine does not flake while a real regression (a per-file database
transaction, a quadratic duplicate check, a full rebuild per batch) still fails."""
import struct
import time

import pytest
from PySide6.QtWidgets import QApplication

from moum_player.library import importer
from moum_player.library.importer import LibraryIndex
from moum_player.library.player_db import LibRow, PlayerDB
from synth import make_deck_db, random_tracks

N_FILES = 10_000
FRAMES = 400                     # 0.05 s at 8 kHz, 16-bit mono


def _info(fields: dict) -> bytes:
    body = b"INFO"
    for k, v in fields.items():
        b = v.encode("utf-8") + b"\0"
        if len(b) % 2:
            b += b"\0"
        body += k.encode() + struct.pack("<I", len(b)) + b
    return b"LIST" + struct.pack("<I", len(body)) + body


def tiny_wav(title: str, artist: str, album: str, seed: int) -> bytes:
    fmt = b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, 8000, 16000, 2, 16)
    pcm = struct.pack("<h", seed % 30000) * FRAMES
    data = b"data" + struct.pack("<I", len(pcm)) + pcm
    info = _info({"INAM": title, "IART": artist, "IPRD": album})
    body = b"WAVE" + fmt + info + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


@pytest.fixture
def many_files(tmp_path):
    root = tmp_path / "big_import"
    t = time.perf_counter()
    made = set()
    for i in range(N_FILES):
        artist, album = f"Artist {i // 400}", f"Album {i // 12}"
        d = root / artist / album
        if d not in made:
            d.mkdir(parents=True, exist_ok=True)
            made.add(d)
        (d / f"{i % 12 + 1:02d} track {i}.wav").write_bytes(tiny_wav(f"Track {i}", artist, album, i))
    print(f"\n[import 10k] wrote {N_FILES:,} files in {time.perf_counter() - t:.1f}s")
    return root


def test_import_10k_files(many_files, tmp_path):
    deck = [(f"C:/music/{t['artist']}/{t['album']}/{n}.aiff", t["title"], t["artist"], t["album"], t["duration_sec"])
            for n, t in enumerate(random_tracks(20_000))]
    t0 = time.perf_counter()
    index = LibraryIndex(deck)
    t_index = time.perf_counter() - t0
    t0 = time.perf_counter()
    r = importer.scan([str(many_files)], index=index)
    t_scan = time.perf_counter() - t0
    assert len(r.items) == N_FILES and not r.duplicates and not r.unreadable
    db = PlayerDB()
    batches = []
    t0 = time.perf_counter()
    res = importer.run(r, "link", on_rows=lambda rows, fx: (batches.append(len(rows)), db.add_library(rows)))
    t_link = time.perf_counter() - t0
    assert len(res.added) == N_FILES and len(db.library_rows()) == N_FILES and max(batches) <= 250
    t0 = time.perf_counter()
    rows = db.library_rows()
    t_rows = time.perf_counter() - t0
    # the same 10,000 again: all duplicates (same files), found through the index of 30,000
    index2 = LibraryIndex(deck + [(x.path, x.title, x.artist, x.album, x.duration) for x in rows])
    t0 = time.perf_counter()
    r2 = importer.scan([str(many_files)], index=index2)
    t_rescan_dups = time.perf_counter() - t0
    assert r2.count(importer.IN_LIBRARY) == N_FILES
    t0 = time.perf_counter()
    res_c = importer.run(r, "copy", tmp_path / "organised")
    t_copy = time.perf_counter() - t0
    assert len(res_c.added) == N_FILES and not res_c.failed
    t0 = time.perf_counter()
    out = importer.rescan(rows)
    t_rescan = time.perf_counter() - t0
    assert out.unchanged == N_FILES
    db.close()
    print(f"[import 10k] index20k={t_index*1000:.0f}ms scan={t_scan:.1f}s ({N_FILES / t_scan:,.0f} files/s) "
          f"link+db={t_link:.1f}s rows={t_rows*1000:.0f}ms dup-scan={t_rescan_dups:.1f}s copy={t_copy:.1f}s "
          f"rescan={t_rescan:.1f}s")
    assert t_index < 3.0
    assert t_scan < 90.0 and t_rescan_dups < 90.0
    assert t_link < 15.0 and t_rows < 3.0
    assert t_copy < 120.0 and t_rescan < 30.0


def test_window_with_20k_deck_and_10k_own_songs(qtbot, deck_db_path):
    from moum_player.audio.engine import PlayerEngine
    from moum_player.audio.output import NullOutput
    from moum_player.settings import Settings
    from moum_player.ui.main_window import MainWindow

    make_deck_db(deck_db_path, random_tracks(20_000))
    db = PlayerDB()
    own = [LibRow(path=f"D:/own/{i // 100}/{i}.flac", title=f"Own {i}", artist=f"A{i // 300}", album=f"B{i // 12}",
                  duration=200.0, file_format="flac", track_number=i % 12 + 1) for i in range(10_000)]
    # 50 of them are files deck has too: shown once
    deck_paths = [t["rel_path"] for t in random_tracks(20_000)[:50]]
    own += [LibRow(path=p, title="dup") for p in deck_paths]
    db.add_library(own)
    db.close()
    t = time.perf_counter()
    win = MainWindow(Settings(), PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False),
                     device_lister=lambda: [])
    qtbot.addWidget(win)
    win.setMinimumSize(0, 0)
    win.resize(1440, 900)
    win.show()
    qtbot.waitExposed(win)
    QApplication.processEvents()
    t_build = time.perf_counter() - t
    assert len(win.cache.tracks) == 30_000
    t = time.perf_counter()
    win._own_changed()
    win.repaint()
    t_own = time.perf_counter() - t
    t = time.perf_counter()
    win.load_library(force=True)
    win.repaint()
    t_reload = time.perf_counter() - t
    v = win.songs_pane
    sb = v.verticalScrollBar()
    t = time.perf_counter()
    for i in range(50):
        sb.setValue(int(sb.maximum() * i / 49))
        v.viewport().repaint()
    t_scroll = time.perf_counter() - t
    t = time.perf_counter()
    for q in ("o", "ow", "own", "own 1"):
        win.search.setText(q)
        win._search_timer.stop()
        win.refresh()
    t_search = time.perf_counter() - t
    print(f"\n[UI 20k+10k own] build={t_build*1000:.0f}ms own-changed={t_own*1000:.0f}ms "
          f"reload={t_reload*1000:.0f}ms scroll50={t_scroll*1000:.0f}ms search4={t_search*1000:.0f}ms")
    assert t_build < 10.0 and t_own < 3.0 and t_reload < 4.0 and t_scroll < 2.5 and t_search < 2.0
