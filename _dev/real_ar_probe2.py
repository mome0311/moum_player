import sys, time
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src")]
from moum_player.library import accuraterip as ar, cdrom
from moum_player.library.online_lookup import default_fetcher
dev = cdrom.open_drive("E:")
toc = dev.read_toc()
ids = ar.disc_ids(toc)
es = ar.fetch_db(ids, default_fetcher())
tn = int(sys.argv[1]) if len(sys.argv) > 1 else 3
t = next(x for x in toc.tracks if x.number == tn)
M = 6
ext = cdrom.CdTrack(t.number, t.start - M, t.end + M)
t0 = time.time()
frames, rep = cdrom.rip_track(dev, ext, secure=False)
print("read", time.time() - t0, rep)
w = ar.words(frames)
n = (t.end - t.start) * 588
base = M * 588
targets = {es[0].tracks[tn - 1].crc: es[0].tracks[tn - 1].confidence}
hits = ar.find_offsets(w, base, n, targets)
print("v1 hits", hits)
# v2 brute force around
db = es[0].tracks[tn - 1]
for o in range(-100, 101):
    fr = frames[base + o: base + o + n]
    v1, v2 = ar.checksums(fr, False, False)
    if v2 == db.crc or v1 == db.crc:
        print("full match offset", o, "v1" if v1 == db.crc else "v2")
        off = o
        break
else:
    off = None
print("off", off)
if off is not None:
    # crc450 formulas
    fr = frames[base + off: base + off + n]
    ww = ar.words(fr)
    a, b = 450 * 588, 451 * 588
    seg = ww[a:b].astype(np.uint64)
    pos_global = np.arange(a + 1, b + 1, dtype=np.uint64)
    pos_local = np.arange(1, 589, dtype=np.uint64)
    for name, pos in (("global", pos_global), ("local", pos_local), ("global0", pos_global - 1), ("local0", pos_local - 1)):
        print(name, f"{int(((seg * pos) & np.uint64(0xFFFFFFFF)).sum()) & 0xFFFFFFFF:08x}", "want", f"{db.crc450:08x}")
    print("plain sum", f"{int(seg.sum()) & 0xFFFFFFFF:08x}")
dev.close()
