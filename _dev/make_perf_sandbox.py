"""Build large SYNTHETIC libraries for speed measurements: _dev/perf_sandbox/n<N>/ (git-ignored).

    venv\\Scripts\\python.exe _dev\\make_perf_sandbox.py 2400 20000 50000      (sizes; default 20000)

Each size gets:
    deck_data/local_library.db   moum deck database: N songs in realistic albums (about 10 songs each, ~3
                                 albums per artist, Japanese and English names), added dates over years,
                                 hot cues / loops on ~10 %, two playlists
    player_data/player.db        the player's own songs (~3 % of N, imported) + overrides on ~8 % (source,
                                 an edited title, an added date) + settings.json (ja, dark)
    music/                       real small FLAC files with an embedded cover for the first ~60 albums (so
                                 the first screen has covers to read); every other path does not exist
                                 (moum player must cope with that cheaply)

Never touches your real library or app data. Measure with _dev/perf_startup.py.
"""
from __future__ import annotations

import json
import os
import random
import shutil
import sqlite3
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "tests"))

OUT = ROOT / "perf_sandbox"
REAL_ALBUMS = 60          # albums whose songs are real files with a cover

EN = ["love", "night", "blue", "city", "dream", "fire", "rain", "gold", "echo", "moon", "river", "ghost", "summer",
      "neon", "stone", "paper", "wind", "salt", "glass", "wild", "drive", "ocean", "light", "shadow", "velvet"]
JA = ["夜明け", "青い", "東京", "夢", "星", "雨", "花火", "海", "風", "月", "光", "記憶", "未来", "春", "夏", "秋", "冬",
      "空", "街", "恋"]
KEYS = [f"{n}{l}" for n in range(1, 13) for l in "AB"]


def png(rgb: tuple[int, int, int], size: int = 64) -> bytes:
    """A plain-colour PNG (no PIL needed)."""
    row = b"\x00" + bytes(rgb) * size
    raw = zlib.compress(row * size)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def real_flac(path: Path, title: str, artist: str, album: str, track: int, cover: bytes) -> None:
    import mutagen.flac
    import numpy as np
    import soundfile as sf

    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.zeros((2205, 2), dtype=np.float32), 22050, subtype="PCM_16")
    f = mutagen.flac.FLAC(str(path))
    f["title"], f["artist"], f["album"], f["tracknumber"] = title, artist, album, str(track)
    pic = mutagen.flac.Picture()
    pic.type, pic.mime, pic.data = 3, "image/png", cover
    f.add_picture(pic)
    f.save()


def library(n: int, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)

    def name(ja: bool, words: int) -> str:
        if ja:
            return "".join(rng.choice(JA) for _ in range(words))
        return " ".join(rng.choice(EN).title() for _ in range(words))

    rows, i = [], 0
    while len(rows) < n:
        ja = rng.random() < 0.3
        artist = name(ja, 2) + ("" if rng.random() < 0.8 else f" {i}")
        for _a in range(rng.randint(1, 5)):
            album = name(ja, rng.randint(1, 3))
            year = rng.randint(1975, 2026)
            added = (f"{rng.randint(2014, 2026)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
                     f"T{rng.randint(0, 23):02d}:00:00")
            various = rng.random() < 0.05
            for tno in range(1, rng.randint(6, 15)):
                if len(rows) >= n:
                    break
                tart = name(rng.random() < 0.3, 2) if various else artist
                rows.append({
                    "rel_path": "", "title": name(ja, rng.randint(1, 4)) + ("" if rng.random() < 0.9 else " (Remix)"),
                    "artist": tart, "album": album, "genre": rng.choice(["House", "Techno", "J-Pop", "Ambient", ""]),
                    "year": year, "duration_sec": rng.uniform(90, 480),
                    "bpm": rng.uniform(70, 175) if rng.random() < 0.7 else None,
                    "musical_key": rng.choice(KEYS) if rng.random() < 0.7 else "",
                    "track_number": tno, "disc_number": 1, "file_format": "flac", "added_at": added,
                    "_dir": f"{artist}/{album}", "_file": f"{tno:02d} {i:06d}.flac",
                })
                i += 1
            i += 1
    return rows


def build(n: int) -> Path:
    from synth import make_deck_db

    base = OUT / f"n{n}"
    if base.exists():
        shutil.rmtree(base)
    music = base / "music"
    rows = library(n)
    albums_seen: dict[str, int] = {}
    rng = random.Random(3)
    covers: dict[str, bytes] = {}
    for r in rows:
        d, f = r.pop("_dir"), r.pop("_file")
        p = music / d / f
        r["rel_path"] = str(p)
        if d not in albums_seen:
            albums_seen[d] = len(albums_seen)
        if albums_seen[d] < REAL_ALBUMS:       # real files with a cover; the rest do not exist
            if d not in covers:
                covers[d] = png((rng.randrange(40, 220), rng.randrange(40, 220), rng.randrange(40, 220)))
            real_flac(p, r["title"], r["artist"], r["album"], r["track_number"], covers[d])
    deck_dir = base / "deck_data"
    deck_dir.mkdir(parents=True)
    db = deck_dir / "local_library.db"
    make_deck_db(db, rows, playlists=[("Big set", list(range(1, min(n, 3000) + 1, 3))),
                                      ("Warm-up", list(range(5, min(n, 400))))])
    c = sqlite3.connect(db)
    with c:
        cues, loops = [], []
        for tid in range(1, n + 1, 10):
            for k in range(1, 5):
                cues.append((tid, k, 10.0 * k, "#E5484D", "" if k > 1 else "Intro"))
            loops.append((tid, 40.0, 48.0, ""))
        c.executemany("INSERT INTO cue_points (track_id, idx, position_sec, color, name) VALUES (?,?,?,?,?)", cues)
        c.executemany("INSERT INTO loops (track_id, start_sec, end_sec, name) VALUES (?,?,?,?)", loops)
    c.close()

    pdir = base / "player_data"
    pdir.mkdir(parents=True)
    os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(pdir)
    from moum_player.library.player_db import LibRow, Override, PlayerDB

    pdb = PlayerDB(pdir / "player.db")
    own = []
    for j in range(max(20, n // 33)):
        p = music / "Imported" / f"Own Album {j // 10}" / f"{j % 10 + 1:02d} own {j}.flac"
        own.append(LibRow(path=str(p), title=f"Own song {j}", artist=f"Own Artist {j // 50}",
                          album=f"Own Album {j // 10}", track_number=j % 10 + 1, duration=200.0,
                          file_format="flac", added_at=f"2025-{j % 12 + 1:02d}-01T00:00:00", missing=j % 2 == 0))
    pdb.add_library(own)
    ovs = []
    srcs = ("bandcamp", "beatport", "itunes", "cd", "other")
    for k, r in enumerate(rows):
        if k % 12 == 0:
            ovs.append(Override(path=r["rel_path"], source=srcs[k % 5],
                                title=(r["title"] + " (edit)") if k % 48 == 0 else None,
                                added_at="2019-05-01T12:00:00" if k % 24 == 0 else None))
    pdb.save_overrides(ovs)
    # Resume where I left off: a song in the middle + an Up next of 20
    pdb.set_session({"current": rows[n // 2]["rel_path"], "position": "30.0",
                     "up_next": json.dumps([rows[(n // 2 + 7 * k) % n]["rel_path"] for k in range(1, 21)])})
    pdb.close()
    (pdir / "settings.json").write_text(json.dumps({
        "language": "ja", "theme": "dark", "dark_default_done": True, "import_dest": str(music),
        "last_view": "songs", "analyze_bpm": True}, ensure_ascii=False, indent=2), encoding="utf-8")
    real = sum(1 for _ in music.rglob("*.flac"))
    print(f"n{n}: {n:,} deck songs, {len(own):,} own, {len(ovs):,} overrides, {real} real files -> {base}")
    return base


def main() -> None:
    for n in [int(a) for a in sys.argv[1:]] or [20000]:
        build(n)


if __name__ == "__main__":
    main()
