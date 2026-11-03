"""The mock-up's own sample library (moum player UI.dc.html: ALB / TRACKS / PLAYLISTS, same seeded
random numbers), as a synthetic moum deck database - so screenshots of the real app can be put
next to the mock-up's. Paths are made up (no audio) except the files written by the caller."""
from __future__ import annotations

ALB = [
    ("Low Tide Sessions", "Neon Tidal", 2021, ["Harbour Lights", "Glass Harbour", "Salt Line", "Breakwater", "Undertow", "Pier at Six"]),
    ("Paper Monuments", "Cyan Press", 2019, ["Overprint", "Register Mark", "Halftone Sky", "Bleed", "Proof Sheet", "Plate Four"]),
    ("Arcade Ritual", "Arcade Ritual", 2022, ["Static Bloom", "Parallel Streets", "Coin Return", "High Score", "Attract Mode", "Continue?"]),
    ("Night Ledger", "Ferris & Vale", 2020, ["Midnight Ledger", "Copper Rooms", "Late Account", "Balance", "Quiet Hours", "Closing"]),
    ("Tape Weather", "Lumen Tape", 2018, ["Signal / Noise", "Wow & Flutter", "Hiss", "Cassette Rain", "Leader Tape", "Side B"]),
    ("Index of Rooms", "Velvet Index", 2023, ["Afterimage", "Ink Bleed", "Room 12", "Hallway", "Annex", "Glass Door"]),
    ("Tram Line", "Mori Kenta", 2017, ["Tram Line 9", "Platform", "Tram Line 4", "Last Stop", "Overhead Wire", "Depot"]),
    ("Soft Machines", "Halden", 2024, ["Idle Loop", "Warm Start", "Soft Reset", "Fan Noise", "Sleep Mode", "Wake"]),
]
KEYS = ["8A", "11B", "2A", "1A", "6A", "10A", "8B", "3A", "12A", "11A", "4A", "2B", "1B", "5A", "9B", "7A"]
AGEN = ["House", "Electronic", "Tech House", "Techno", "Ambient", "Techno", "Downtempo", "Ambient"]
PLAYLISTS = [("Friday Peak", [2, 8, 13, 19, 24, 26, 31, 36]), ("Warm-up", [1, 4, 9, 15, 22, 30, 40, 43, 45]),
             ("Morning", [37, 38, 44, 46, 47, 48]), ("B2B 10/03", [3, 7, 12, 14, 18, 20, 27, 33, 35, 41])]
UP_NEXT = [8, 13, 19, 24, 26]       # the mock-up's queue
CURRENT = 2                         # Glass Harbour
POSITION = 142


def _jsround(x: float) -> int:
    import math

    return int(math.floor(x + 0.5))


def tracks(root: str = "D:/Music") -> list[dict]:
    seed = 7

    def rnd() -> float:
        nonlocal seed
        seed = (seed * 16807) % 2147483647
        return seed / 2147483647

    out = []
    for ai, (album, artist, year, titles) in enumerate(ALB):
        for i, title in enumerate(titles):
            analysed = not (ai == 7 and i > 2)
            dur = _jsround(180 + rnd() * 240)
            bpm = _jsround(88 + rnd() * 46) if analysed else None
            key = KEYS[int(rnd() * len(KEYS))] if analysed else None
            ext = ".m4a" if (ai == 6 and i == 2) else ".flac"
            out.append({
                "rel_path": f"{root}/{artist}/{album}/{i + 1:02d} {title.replace('/', '-')}{ext}",
                "title": title, "artist": artist, "album": album, "genre": AGEN[ai], "year": year,
                "duration_sec": float(dur), "bpm": float(bpm) if bpm else None, "musical_key": key or "",
                "track_number": i + 1, "disc_number": 1, "file_format": ext[1:],
            })
    return out
