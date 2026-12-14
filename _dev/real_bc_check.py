r"""Real-world check (public metadata / artwork only, generic User-Agent; reads the CD in the drive, writes nothing
but pictures under _dev/screens/BC_real_cands/):
    venv\Scripts\python.exe _dev\real_bc_check.py [E:]
Reads the disc's TOC and CD-Text, looks the disc up on MusicBrainz, prints the barcode / genre, gathers every cover
candidate and saves the pictures."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from moum_player.library import cd_meta, cdrom, cover_fetch  # noqa: E402
from moum_player.library.online_lookup import default_fetcher  # noqa: E402

drive = sys.argv[1] if len(sys.argv) > 1 else "E:"
dev = cdrom.open_drive(drive)
try:
    toc = dev.read_toc()
    text = dev.read_cdtext()
finally:
    dev.close()
print("tracks:", [(t.number, round(t.seconds)) for t in toc.tracks])
print("disc id:", cd_meta.disc_id(toc))
print("CD-Text:", "none" if text is None else json.dumps(text.__dict__, ensure_ascii=False, indent=1))
f = default_fetcher()
lk = cd_meta.lookup(toc, f)
print("lookup:", lk.status, [(r.title, r.artist, r.country, r.barcode, r.genre, r.mbid, r.group_mbid) for r in lk.releases])
if not lk.releases:
    sys.exit(0)
rel = lk.releases[0]
print("barcode:", repr(rel.barcode), "genre:", repr(rel.genre))
for cc in cd_meta._store_countries(rel):
    for name, fn in (("itunes-upc", lambda: cover_fetch.itunes_upc_candidates(rel.barcode, f, cc)),
                     ("itunes-text", lambda: cover_fetch.itunes_candidates(rel.artist, rel.title, f, 2, cc))):
        try:
            print(name, repr(cc), [(c.title, c.artist, c.full_url) for c in fn()])
        except Exception as exc:  # noqa: BLE001
            print(name, repr(cc), "ERROR", exc)
for name, fn in (("deezer-upc", lambda: cover_fetch.deezer_upc_candidates(rel.barcode, f)),
                 ("deezer-text", lambda: cover_fetch.deezer_candidates(rel.artist, rel.title, f, 4))):
    try:
        print(name, [(c.title, c.artist, c.full_url) for c in fn()])
    except Exception as exc:  # noqa: BLE001
        print(name, "ERROR", exc)
cands = cd_meta.gather_covers(rel, f)
out = ROOT / "_dev" / "screens" / "BC_real_cands"
out.mkdir(parents=True, exist_ok=True)
for old in out.glob("*"):
    old.unlink()
for i, c in enumerate(cands):
    ext = "png" if (c.full or b"")[:4] == b"\x89PNG" else "jpg"
    (out / f"cand_{i}_{c.kind}.{ext}").write_bytes(c.full)
    print(i, c.kind, c.source, c.title, "|", c.artist, c.full_url, len(c.full), "bytes")
d = cd_meta.default_candidate(cands)
print("default:", None if d is None else (d.kind, d.full_url))
