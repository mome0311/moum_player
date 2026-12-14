r"""Real-world check of the cover candidates for one release (public metadata / artwork only, generic User-Agent, no
CD, no library). Looks the release up by catalogue number on MusicBrainz, gathers the candidates, saves them.
Run:  venv\Scripts\python.exe _dev\real_cover_check.py WPCR-18722   ->  _dev/screens/FIX_cover_default_real.jpg
      (+ _dev/screens/real_cands/cand_N_<kind>.*)"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from moum_player.library import cd_meta  # noqa: E402
from moum_player.library.online_lookup import default_fetcher  # noqa: E402

catno = sys.argv[1] if len(sys.argv) > 1 else "WPCR-18722"
f = default_fetcher()
data = f.get_json("https://musicbrainz.org/ws/2/release/", {"query": f"catno:{catno}", "fmt": "json", "limit": 5})
rels = data.get("releases") or []
print("releases found:", [(r["id"], r.get("title"), r.get("country"), r.get("date"),
                           (r.get("release-group") or {}).get("id")) for r in rels])
r = rels[0]
rel = cd_meta.ReleaseMeta(title=r.get("title", ""), artist=" ".join(
    (c.get("name") or "") + (c.get("joinphrase") or "") for c in r.get("artist-credit") or []).strip(),
    year=int(r["date"][:4]) if r.get("date") else None, country=r.get("country") or "", mbid=r["id"],
    group_mbid=(r.get("release-group") or {}).get("id", ""), source="musicbrainz")
print("release:", rel.title, "|", rel.artist, "|", rel.country, rel.mbid, rel.group_mbid)
cands = cd_meta.gather_covers(rel, f)
out = ROOT / "_dev" / "screens" / "real_cands"
out.mkdir(parents=True, exist_ok=True)
for i, c in enumerate(cands):
    ext = "png" if (c.full or b"")[:4] == b"\x89PNG" else "jpg"
    (out / f"cand_{i}_{c.kind}.{ext}").write_bytes(c.full)
    print(i, c.kind, c.title, c.full_url, len(c.full), "bytes")
d = cd_meta.default_candidate(cands)
if d is not None:
    (ROOT / "_dev" / "screens" / "FIX_cover_default_real.jpg").write_bytes(d.full)
    print("default:", d.kind, d.full_url)
else:
    print("no candidates")
