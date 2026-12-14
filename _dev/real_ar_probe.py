"""Real-drive AccurateRip probe (drive E: by default): ids, DB entries, drive model. Reads the disc only."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src")]
from moum_player.library import accuraterip as ar, cdrom
from moum_player.library.online_lookup import default_fetcher

drv = sys.argv[1] if len(sys.argv) > 1 else "E:"
dev = cdrom.open_drive(drv)
toc = dev.read_toc()
print("model:", dev.drive_model())
print("tracks:", [(t.number, t.start, t.end, t.audio) for t in toc.tracks], "leadout", toc.leadout)
ids = ar.disc_ids(toc)
print("ids:", ids, ids.url)
try:
    es = ar.fetch_db(ids, default_fetcher()); data=None
    pass
    print("entries:", len(es))
    for e in es:
        print([ (t.confidence, f"{t.crc:08x}", f"{t.crc450:08x}") for t in e.tracks])
except LookupError:
    print("not in db")
dev.close()
