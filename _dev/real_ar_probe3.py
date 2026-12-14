import sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src")]
from moum_player.library import accuraterip as ar, cdrom
from moum_player.library.online_lookup import default_fetcher
dev = cdrom.open_drive("E:")
toc = dev.read_toc()
es = ar.fetch_db(ar.disc_ids(toc), default_fetcher())
t0 = time.time()
def rd(first, count):
    fr, rep = cdrom.rip_track(dev, cdrom.CdTrack(0, first, first + count), secure=False)
    return fr
print(ar.detect_offset(toc, es, rd), time.time() - t0)
