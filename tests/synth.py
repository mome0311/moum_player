"""Builders for synthetic moum deck databases and audio files (tmp only)."""
from __future__ import annotations

import random
import sqlite3
from pathlib import Path

import numpy as np
import soundfile as sf

from deck_schema import INDEXES, MIGRATION_SQL, SCHEMA


def make_deck_db(path: Path, tracks: list[dict], playlists: list[tuple[str, list[int]]] = ()) -> Path:
    """tracks: dicts with at least rel_path; ids are assigned 1..n in order."""
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    for sql in MIGRATION_SQL:
        try:
            conn.execute(sql)
        except sqlite3.OperationalError:
            pass
    conn.executescript(INDEXES)
    for i, t in enumerate(tracks, 1):
        row = {"id": i, "added_at": f"2026-01-{(i % 28) + 1:02d}T00:00:00", **t}
        cols = ", ".join(row)
        conn.execute(f"INSERT INTO tracks ({cols}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
    for pid, (name, ids) in enumerate(playlists, 1):
        conn.execute("INSERT INTO playlists (id, name, created_at) VALUES (?,?,?)", (pid, name, "2026-01-01"))
        for pos, tid in enumerate(ids):
            conn.execute("INSERT INTO playlist_tracks VALUES (?,?,?)", (pid, tid, pos))
    conn.commit()
    conn.close()
    return path


def random_tracks(n: int, seed: int = 1, root: str = "C:/music") -> list[dict]:
    rng = random.Random(seed)
    words = ["love", "night", "blue", "city", "dream", "fire", "rain", "gold", "echo", "moon", "river", "ghost",
             "summer", "neon", "stone", "paper", "wind", "salt", "glass", "wild"]
    artists = [f"{rng.choice(words).title()} {rng.choice(words).title()}" for _ in range(max(10, n // 40))]
    out = []
    for i in range(n):
        artist = rng.choice(artists)
        album = f"{rng.choice(words).title()} {rng.randrange(1, 9)}"
        out.append({
            "rel_path": f"{root}/{artist}/{album}/{i:05d}.aiff",
            "title": f"{rng.choice(words).title()} {rng.choice(words)} {i}",
            "artist": artist, "album": album, "genre": "x", "year": rng.randrange(1970, 2026),
            "duration_sec": rng.uniform(90, 400), "bpm": rng.uniform(70, 170), "track_number": i % 12 + 1,
            "disc_number": 1, "file_format": "aiff",
        })
    return out


def write_audio(path: Path, frames: int, rate: int = 44100, channels: int = 2, kind: str = "const",
                value: float = 0.5, freq: float = 1000.0, subtype: str | None = None) -> Path:
    t = np.arange(frames)
    if kind == "const":
        data = np.full((frames, channels), value, dtype=np.float32)
    elif kind == "sine":
        data = np.tile((0.5 * np.sin(2 * np.pi * freq * t / rate)).astype(np.float32)[:, None], (1, channels))
    elif kind == "ramp":   # unique, increasing sample values: reveals gaps / repeats exactly
        data = np.tile((t / max(1, frames)).astype(np.float32)[:, None], (1, channels)) * value
    else:
        raise ValueError(kind)
    fmt = "AIFF" if Path(path).suffix.lower() == ".aif" else None
    sf.write(str(path), data, rate, subtype=subtype, format=fmt)
    return path
