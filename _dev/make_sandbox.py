"""Build the verification sandbox: _dev/sandbox/ inside the project, never the user's real library.

Everything moum player reads or writes while testing by hand lives here:

  _dev/sandbox/
    player_data/      moum player's app data (settings.json, player.db)      MOUM_PLAYER_APP_DATA_DIR
    deck_data/        a moum deck database (local_library.db, read by moum player) MOUM_DECK_APP_DATA_DIR
    library/Music/    the library folder (Artist / Album / [Disc n /] NN Title)  MOUM_PLAYER_MUSIC_DIR
    incoming/         folders and files to import (Add folder… / drop)
    old_music/        songs added "in place" by an older moum player (outside the library folder)
    itunes/           an iTunes "Library.xml" export and its iTunes Media folder

The songs are short synthetic pieces (a kick on every beat at a known tempo + a chord), so
playback, gapless, the BPM analysis and the duplicate / tag tools all have something real to work
on. Cases covered: multi-disc albums (Disc 1 / Disc 2 folders), a compilation, Japanese tags,
Shift_JIS tags read as Latin-1 (garbled), BPM / key tags, songs moum deck has / has not analysed,
duplicates (identical copy, same song in another format), artist-name variants, untagged files, a
song whose file moved (missing), and an iTunes library.

    venv\\Scripts\\python _dev\\make_sandbox.py           build it (kept if it already exists)
    venv\\Scripts\\python _dev\\make_sandbox.py --reset   delete _dev/sandbox and build it again
Then run_sandbox.bat starts moum player on it.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
SANDBOX = ROOT / "_dev" / "sandbox"
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

RATE = 22050
SECONDS = 20.0


# ---- audio -----------------------------------------------------------------------------------------------------------
def tone(bpm: float, root_hz: float, seconds: float = SECONDS, seed: int = 0) -> np.ndarray:
    """A kick on every beat (so the BPM analysis finds `bpm`) over a soft three-note chord."""
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    chord = sum(np.sin(2 * np.pi * root_hz * r * t) for r in (1.0, 1.26, 1.5)) / 3
    x = 0.18 * chord * (0.6 + 0.4 * np.sin(2 * np.pi * 0.25 * t + seed))
    kick_len = int(0.12 * RATE)
    k = np.arange(kick_len) / RATE
    kick = np.sin(2 * np.pi * (110 - 400 * k) * k) * np.exp(-k * 30)
    step = 60.0 / bpm * RATE
    i = 0.0
    while int(i) + kick_len < n:
        x[int(i):int(i) + kick_len] += 0.7 * kick
        i += step
    fade = int(0.05 * RATE)
    x[:fade] *= np.linspace(0, 1, fade)
    x[-fade:] *= np.linspace(1, 0, fade)
    return np.clip(x, -1, 1).astype(np.float32)


def write(path: Path, bpm: float, root_hz: float, seed: int = 0, seconds: float = SECONDS) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    ext = path.suffix.lower()
    fmt = {".aif": "AIFF", ".aiff": "AIFF", ".wav": "WAV", ".flac": "FLAC", ".mp3": "MP3"}[ext]
    sf.write(str(path), tone(bpm, root_hz, seconds, seed), RATE, format=fmt)
    return path


def tag(path: Path, title="", artist="", album="", album_artist="", genre="", year=None, track=None, disc=None,
        bpm=None, key="", latin1=False) -> Path:
    ext = path.suffix.lower()
    if ext == ".flac":
        from mutagen.flac import FLAC

        f = FLAC(str(path))
        for k, v in (("title", title), ("artist", artist), ("album", album), ("albumartist", album_artist),
                     ("genre", genre), ("initialkey", key)):
            if v:
                f[k] = v
        for k, v in (("date", year), ("tracknumber", track), ("discnumber", disc), ("bpm", bpm)):
            if v:
                f[k] = str(v)
        f.save()
        return path
    from mutagen import id3

    if ext == ".wav":
        from mutagen.wave import WAVE as Kind
    elif ext in (".aif", ".aiff"):
        from mutagen.aiff import AIFF as Kind
    else:
        from mutagen.mp3 import MP3 as Kind
    f = Kind(str(path))
    if f.tags is None:
        f.add_tags()
    enc = 0 if latin1 else 3
    for frame, v in ((id3.TIT2, title), (id3.TPE1, artist), (id3.TALB, album), (id3.TPE2, album_artist),
                     (id3.TCON, genre), (id3.TKEY, key)):
        if v:
            f.tags.add(frame(encoding=enc, text=[v]))
    for frame, v in ((id3.TDRC, year), (id3.TRCK, track), (id3.TPOS, disc), (id3.TBPM, bpm)):
        if v:
            f.tags.add(frame(encoding=enc, text=[str(v)]))
    f.save()
    return path


def sjis_as_latin1(text: str) -> str:
    return text.encode("cp932").decode("latin-1")


def song(path: Path, tempo: float, hz: float, seed: int = 0, **tags) -> Path:
    write(path, tempo, hz, seed)
    return tag(path, **tags)


def add_cues(db: Path) -> None:
    """Hot cues and loops "set in moum deck" on a few library songs (deck track ids 1, 2, 8), so the
    seek bar has something to show. The songs are SECONDS long."""
    import sqlite3

    cues = [(1, 1, 2.0, "#E5484D", "Intro"), (1, 2, 7.5, "#30A46C", "Drop"), (1, 3, 15.0, "#3B82F6", ""),
            (2, 1, 4.0, "#F5A524", "Vocal"), (2, 4, 12.0, "#8E4EC6", "Break"),
            (8, 1, 1.0, "#E5484D", ""), (8, 2, 10.0, "#30A46C", "Chorus")]
    loops = [(1, 7.5, 9.5, "Drop loop"), (8, 10.0, 12.0, "")]
    c = sqlite3.connect(db)
    with c:
        c.execute("DELETE FROM cue_points")
        c.execute("DELETE FROM loops")
        c.executemany("INSERT INTO cue_points (track_id, idx, position_sec, color, name) VALUES (?,?,?,?,?)", cues)
        c.executemany("INSERT INTO loops (track_id, start_sec, end_sec, name) VALUES (?,?,?,?)", loops)
    c.close()


# ---- the sandbox -----------------------------------------------------------------------------------------------------
def build() -> None:
    lib = SANDBOX / "library" / "Music"
    deck_rows: list[dict] = []

    def deck(path: Path, analysed: bool, bpm: float, key: str, **t) -> None:
        row = {"rel_path": str(path), "title": t.get("title", ""), "artist": t.get("artist", ""),
               "album": t.get("album", ""), "duration_sec": SECONDS, "file_format": path.suffix.lstrip(".").lower(),
               "track_number": t.get("track"), "disc_number": t.get("disc"), "year": t.get("year"),
               "genre": t.get("genre", "")}
        if analysed:
            row.update(bpm=bpm, musical_key=key)
        deck_rows.append(row)

    # 1. the library folder - moum deck scans it; most songs analysed there
    library = [
        ("Porter Robinson/Nurture/01 Lifelines.flac", 124, "8A", True,
         dict(title="Lifelines", artist="Porter Robinson", album="Nurture", year=2021, track=1, genre="Electronic")),
        ("Porter Robinson/Nurture/02 Look at the Sky.flac", 120, "9B", True,
         dict(title="Look at the Sky", artist="Porter Robinson", album="Nurture", year=2021, track=2, genre="Electronic")),
        ("Thomas Bangalter/Mythologies/Disc 1/01 Ouverture.aiff", 96, "5A", True,
         dict(title="Ouverture", artist="Thomas Bangalter", album="Mythologies", year=2023, track=1, disc=1)),
        ("Thomas Bangalter/Mythologies/Disc 1/02 Apollon.aiff", 100, "7A", True,
         dict(title="Apollon", artist="Thomas Bangalter", album="Mythologies", year=2023, track=2, disc=1)),
        ("Thomas Bangalter/Mythologies/Disc 2/01 Daphné.aiff", 88, "2B", True,
         dict(title="Daphné", artist="Thomas Bangalter", album="Mythologies", year=2023, track=1, disc=2)),
        ("RADWIMPS/天気の子/01 祝祭.wav", 132, "", False,
         dict(title="祝祭", artist="RADWIMPS", album="天気の子", year=2019, track=1, genre="J-Pop")),
        ("RADWIMPS/天気の子/02 グランドエスケープ.wav", 140, "", False,
         dict(title="グランドエスケープ", artist="RADWIMPS", album="天気の子", year=2019, track=2, genre="J-Pop")),
        ("ena mori/DONE/Disc 1/01 KISS.flac", 128, "10B", True,
         dict(title="KISS", artist="ena mori", album="DONE", year=2022, track=1, disc=1)),
        ("Various Artists/Summer Mix/01 Sunrise.flac", 118, "4A", True,
         dict(title="Sunrise", artist="Aiko Lane", album="Summer Mix", album_artist="Various Artists", track=1)),
        ("Various Artists/Summer Mix/02 Tide.flac", 122, "", False,
         dict(title="Tide", artist="Mono Shore", album="Summer Mix", album_artist="Various Artists", track=2)),
    ]
    for i, (rel, bpm, key, analysed, t) in enumerate(library):
        p = song(lib / rel, bpm, 196 + 22 * i, seed=i, **t)
        deck(p, analysed, bpm, key, **t)

    # 2. to import
    inc = SANDBOX / "incoming"
    song(inc / "Album N" / "1.flac", 126, 262, title="New 1", artist="Newcomer", album="Album N", track=1, year=2024,
         bpm=126, key="11A")
    song(inc / "Album N" / "2.flac", 126, 294, title="New 2", artist="Newcomer", album="Album N", track=2, year=2024)
    song(inc / "Album N" / "3.flac", 110, 330, title="New 3", artist="Newcomer", album="Album N", track=3, year=2024)
    song(inc / "Two Discs" / "CD1" / "01.flac", 90, 220, title="Side A", artist="Duo", album="Two Discs", track=1,
         disc=1)
    song(inc / "Two Discs" / "CD2" / "01.flac", 92, 247, title="Side B", artist="Duo", album="Two Discs", track=1,
         disc=2)
    song(inc / "garbled" / "01.wav", 130, 349, title=sjis_as_latin1("テスト"), artist=sjis_as_latin1("歌手"),
         album=sjis_as_latin1("アルバム"), track=1, latin1=True)
    song(inc / "garbled" / "02.wav", 128, 370, title=sjis_as_latin1("夜明け"), artist=sjis_as_latin1("歌手"),
         album=sjis_as_latin1("アルバム"), track=2, latin1=True)
    # artist-name variants of a song already in the library
    song(inc / "variants" / "a.flac", 124, 392, title="Something Comforting", artist="porter robinson",
         album="Nurture", track=3)
    song(inc / "variants" / "b.flac", 124, 415, title="Mirror", artist="Ｐｏｒｔｅｒ　Ｒｏｂｉｎｓｏｎ", album="Nurture",
         track=4)
    song(inc / "variants" / "c.flac", 120, 440, title="Musician", artist="Porter Robinson feat. Totally Enormous",
         album="Nurture", track=5)
    # duplicates: an identical copy of a library song, and the same song as another format
    dup_src = lib / "Porter Robinson/Nurture/01 Lifelines.flac"
    (inc / "duplicates").mkdir(parents=True, exist_ok=True)
    shutil.copy2(dup_src, inc / "duplicates" / "Lifelines (copy).flac")
    song(inc / "duplicates" / "Look at the Sky.wav", 120, 196 + 22, seed=1, title="Look at the Sky",
         artist="Porter Robinson", album="Nurture", track=2, year=2021)
    # no tags at all: the file name stands in
    write(inc / "untitled track 07.flac", 115, 466)
    try:                                                     # MP3 needs libsndfile >= 1.1
        song(inc / "mp3" / "Radio Edit.mp3", 125, 494, title="Radio Edit", artist="Newcomer", album="Singles")
    except Exception as exc:  # noqa: BLE001
        print("  (no MP3 sample: this libsndfile cannot write MP3 -", exc, ")")

    # 3. songs an older moum player added "in place" (outside the library folder) + one whose file moved
    old = SANDBOX / "old_music"
    o1 = song(old / "Bandcamp" / "Night Drive" / "01 Night Drive.flac", 104, 311, title="Night Drive",
              artist="Neon Coast", album="Night Drive", track=1)
    o2 = song(old / "Bandcamp" / "Night Drive" / "02 Tail Lights.flac", 106, 349, title="Tail Lights",
              artist="Neon Coast", album="Night Drive", track=2)
    moved_from = old / "Bandcamp" / "Night Drive" / "03 Exit.flac"
    moved_to = SANDBOX / "moved_files" / "03 Exit.flac"
    song(moved_to, 108, 392, title="Exit", artist="Neon Coast", album="Night Drive", track=3)

    # 4. an iTunes library export
    it = SANDBOX / "itunes"
    media = it / "iTunes Media"
    a = song(media / "Music" / "Old Band" / "Classic" / "01 First.flac", 98, 262, title="", artist="", album="")
    b = song(media / "Music" / "Old Band" / "Classic" / "02 Second.flac", 99, 294, title="", artist="", album="")
    from p2_helpers import make_itunes_xml

    make_itunes_xml(it / "Library.xml", [
        {"path": a, "Name": "First", "Artist": "Old Band", "Album": "Classic", "Track Number": 1, "BPM": 98},
        {"path": b, "Name": "Second", "Artist": "Old Band", "Album": "Classic", "Track Number": 2}],
        music_folder=media)

    # 5. moum deck's database (scans the library folder; a playlist)
    deck_dir = SANDBOX / "deck_data"
    deck_dir.mkdir(parents=True, exist_ok=True)
    from synth import make_deck_db

    db = make_deck_db(deck_dir / "local_library.db", deck_rows, playlists=[("Warm-up", [1, 2, 9])])
    from moum_player.library import deck_link

    deck_link.register_folders(db, [str(lib)])
    add_cues(db)

    # 6. moum player's own data: settings (library folder = the sandbox's) and the "in place" songs
    pdir = SANDBOX / "player_data"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "settings.json").write_text(json.dumps({"import_dest": str(lib), "language": "ja"}, ensure_ascii=False,
                                                   indent=2), encoding="utf-8")
    os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(pdir)
    from moum_player.library.player_db import LibRow, PlayerDB

    pdb = PlayerDB(pdir / "player.db")
    rows = []
    for p, title, n in ((o1, "Night Drive", 1), (o2, "Tail Lights", 2)):
        st = p.stat()
        rows.append(LibRow(path=str(p), title=title, artist="Neon Coast", album="Night Drive", track_number=n,
                           duration=SECONDS, file_format="flac", size=st.st_size, mtime=st.st_mtime,
                           added_at="2025-03-0%dT12:00:00" % n))
    rows.append(LibRow(path=str(moved_from), title="Exit", artist="Neon Coast", album="Night Drive", track_number=3,
                       duration=SECONDS, file_format="flac", missing=True, added_at="2025-03-03T12:00:00"))
    pdb.add_library(rows)
    pdb.add_folders([(str(old), "link")])
    pdb.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--reset", action="store_true", help="delete _dev/sandbox and build it again")
    args = ap.parse_args()
    if SANDBOX.exists():
        if not args.reset:
            print(f"Sandbox already there: {SANDBOX} (use --reset to build it again)")
            return
        if SANDBOX.parent != ROOT / "_dev" or SANDBOX.name != "sandbox":     # never delete anything else
            raise SystemExit("refusing to delete " + str(SANDBOX))
        shutil.rmtree(SANDBOX)
    print(f"Building the sandbox in {SANDBOX} ...")
    build()
    n = sum(1 for _ in SANDBOX.rglob("*") if _.is_file())
    print(f"Done: {n} files.")


if __name__ == "__main__":
    main()
