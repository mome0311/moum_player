r"""Run the album lookup's candidate search on a sample of the sandbox CD albums, record everything. No apply.
   venv\Scripts\python.exe -X utf8 _dev\cdcat\probe.py OUT.json [N]"""
import json, os, random, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
SB = ROOT / "_dev" / "sandbox_cdcat"
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "app_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck_data")
sys.path[:0] = [str(ROOT / "src")]
from moum_player.library import album_lookup as al
from moum_player.library.online_lookup import Fetcher, OfflineError
from types import SimpleNamespace as NS

class Rec(Fetcher):
    def __init__(self): super().__init__(); self.log = []
    def get_json(self, url, params=None, cancel=None):
        e = {"url": url.replace("https://", "")[:60], "q": (params or {}).get("query")}
        try:
            d = super().get_json(url, params)
        except LookupError:
            e["err"] = "404"; self.log.append(e); raise
        except OfflineError as x:
            e["err"] = "offline:" + str(x); self.log.append(e); raise
        if "releases" in d and params and params.get("query"):
            e["hits"] = [(h.get("score"), h.get("title"), (h.get("artist-credit") or [{}])[0].get("name"), sum(int(m.get("track-count") or 0) for m in h.get("media") or [])) for h in d["releases"][:6]]
            e["count"] = len(d["releases"])
        self.log.append(e)
        return d

def ctx_of(a):
    tr = [al.LocalTrack(track=None, path=t["path"], title=t["title"] or "", artist=t["artist"] or "", album=a["name"],
          album_artist=t["album_artist"] or "", track_no=t["no"], disc_no=t["disc"], duration=t["dur"] or 0.0, year=t["year"]) for t in a["tracks"]]
    c = al.AlbumContext("", a["name"], a["artist"], tr, a["mb_release_id"], a["mb_group_id"], a["barcode"])
    return c

if __name__ == "__main__":
    out = Path(sys.argv[1]); n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    albums = json.load(open(SB / "cd_albums.json", encoding="utf-8"))
    random.Random(7).shuffle(albums)
    ids = json.load(open(SB / "sample_names.json", encoding="utf-8")) if (SB / "sample_names.json").exists() else None
    if ids is None:
        sample = albums[:n]
        json.dump([a["name"] for a in sample], open(SB / "sample_names.json", "w", encoding="utf-8"), ensure_ascii=False)
    else:
        by = {a["name"]: a for a in albums}; sample = [by[x] for x in ids]
    f = Rec(); res = []
    for a in sample:
        f.log = []
        ctx = ctx_of(a)
        r = {"name": a["name"], "artist": ctx.search_artist, "n": a["n"], "queries": None}
        try:
            notes = al.LookupNotes() if hasattr(al, "LookupNotes") else None
            cands = al.find_candidates(ctx, f, True, notes=notes) if notes is not None else al.find_candidates(ctx, f, True)
            if notes is not None:
                r["notes"] = {"queries": notes.queries, "errors": notes.errors, "dropped": notes.dropped}
            r["cands"] = [{"title": c.release.title, "artist": c.release.artist, "n": c.release.track_count, "score": round(c.score, 2),
                           "search": c.search_score, "src": getattr(c, "source", "mb"), "conf": getattr(c, "confidence", None), "via": getattr(c, "via", "")} for c in cands]
        except OfflineError as x:
            r["error"] = str(x); r["cands"] = []
            if notes is not None: r["notes"] = {"queries": notes.queries, "errors": notes.errors, "dropped": notes.dropped}
        r["log"] = f.log
        res.append(r)
        print(a["name"][:40], "|", a["n"], "->", [(c["title"][:25], c["n"], c["score"], c["conf"], c["src"]) for c in r["cands"][:2]] or r.get("error") or "NONE", flush=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
