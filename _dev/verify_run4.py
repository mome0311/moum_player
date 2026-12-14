r"""Check a rip of the real CD in _dev/sandbox_cd/<run>/library: files, durations vs the TOC, audio readable to the
end, tags, and the embedded cover of every file (sha1 vs the expected one in run_result.json). Read-only.
   venv\Scripts\python.exe _dev\verify_run3.py run3"""
import hashlib
import json
import sys
from pathlib import Path

import mutagen
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
SB = ROOT / "_dev" / "sandbox_cd" / sys.argv[1]
res = json.loads((SB / "run_result.json").read_text(encoding="utf-8"))
info = res["info"]
want = info["embedded_expected_sha1"]
files = sorted((SB / "library").rglob("*.aiff"))
print("files:", len(files), "expected cover sha1:", want)
bad = 0
first_cover = None
for f in files:
    m = mutagen.File(f)
    tags = m.tags
    n = int(str(tags["TRCK"].text[0]).split("/")[0])
    dur_toc = info["toc_seconds"][str(n)]
    dur = m.info.length
    sfi = sf.info(str(f))
    frames = 0
    with sf.SoundFile(str(f)) as fh:
        for blk in fh.blocks(blocksize=1 << 16):
            frames += len(blk)
    apic = [v for k, v in tags.items() if k.startswith("APIC")]
    sha = hashlib.sha1(apic[0].data).hexdigest() if apic else ""
    if apic and first_cover is None:
        first_cover = (apic[0].data, apic[0].mime)
    t = {k: str(tags[k].text[0]) for k in ("TALB", "TPE2", "TIT2", "TRCK", "TPOS", "TDRC", "TPUB", "TCON", "TXXX:CATALOGNUMBER") if k in tags}
    ok = abs(dur - dur_toc) < 0.5 and frames == sfi.frames and sha == want
    bad += not ok
    print(f"{'OK ' if ok else 'BAD'} {f.name[:30]:30s} toc={dur_toc:7.2f}s file={dur:7.2f}s frames_read={frames}/{sfi.frames} "
          f"cover_sha1={'match' if sha == want else sha[:8] or 'NONE'} mime={apic[0].mime if apic else ''} {t}")
print("bad files:", bad)
if first_cover:
    ext = "png" if first_cover[0][:4] == b"\x89PNG" else "jpg"
    (SB / f"cover_extracted.{ext}").write_bytes(first_cover[0])
    print("extracted:", SB / f"cover_extracted.{ext}")
