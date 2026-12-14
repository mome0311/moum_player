r"""Real-world check (public MusicBrainz data only, no disc, no library): a well-known Various Artists compilation looked
up by its MBID and parsed with the same code the Import CD window and the album lookup use (cd_meta.parse_full_release).
   venv\Scripts\python.exe _dev\real_va_check.py [mbid]
Without an MBID it searches MusicBrainz for NOW That's What I Call Music! compilations and takes the first release whose
tracks carry "feat." join phrases. Generic User-Agent, one request a second (online_lookup.Fetcher)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src")]

from moum_player.library import cd_meta  # noqa: E402
from moum_player.library.online_lookup import Fetcher, mb_quote  # noqa: E402

f = Fetcher()
URL = "https://musicbrainz.org/ws/2/release/"
mbid = sys.argv[1] if len(sys.argv) > 1 else ""
if not mbid:
    q = f'release:{mb_quote("NOW That\'s What I Call Music")} AND artist:{mb_quote("Various Artists")} AND status:official AND format:CD'
    hits = f.get_json(URL, {"query": q, "fmt": "json", "limit": 12})["releases"]
    for h in hits:
        print("hit", h["id"], h["title"], h.get("date"), h.get("country"), sum(m.get("track-count", 0) for m in h["media"]))
    cands = [h["id"] for h in hits if h.get("score", 0) >= 90][:6]
else:
    cands = [mbid]
for cid in cands:
    data = f.get_json(URL + cid, {"inc": cd_meta.DISCID_INC, "fmt": "json"})
    rel = cd_meta.parse_full_release(data, True)
    feat = [t for t in rel.tracks if " feat" in t.artist.lower() or " & " in t.artist or " x " in t.artist]
    print("release", cid, "|", rel.title, "|", rel.artist, "| compilation:", rel.compilation, "| tracks:", rel.track_count,
          "| with joinphrases:", len(feat))
    if feat or mbid:
        print(json.dumps({"mbid": cid, "title": rel.title, "album_artist": rel.artist, "compilation": rel.compilation,
                          "year": rel.year, "country": rel.country, "label": rel.label, "catalog_no": rel.catalog_no,
                          "tracks": [[t.disc, t.number, t.artist or "(album artist)", t.title] for t in rel.tracks]},
                         ensure_ascii=False, indent=1))
        break
