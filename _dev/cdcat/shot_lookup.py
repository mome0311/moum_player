r"""_dev/screens/CDCAT_lookup_ja.png: the album lookup popup (Japanese, light) for a CD album that the old lookup missed.
Sandbox only: an empty app data dir under _dev/sandbox_cdcat/shot_data; the album's values come from the sandbox copy's
JSON (no real file is opened); candidates from the public services.
   venv\Scripts\python.exe -X utf8 _dev\cdcat\shot_lookup.py "<album name>" """
import json, os, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
SB = ROOT / "_dev" / "sandbox_cdcat"
for d in ("shot_data/app", "shot_data/deck", "shot_data/music"):
    (SB / d).mkdir(parents=True, exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "shot_data/app")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "shot_data/deck")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "shot_data/music")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests"), str(ROOT / "_dev" / "cdcat")]
from PySide6.QtWidgets import QApplication
from conftest import register_cjk_fonts
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.library import album_lookup as al
from moum_player.library.online_lookup import Fetcher
from moum_player.settings import Settings
from moum_player.ui import i18n, online_tools, theme
from moum_player.ui.album_lookup_panel import AlbumLookupPanel
from moum_player.ui.main_window import MainWindow
from probe import ctx_of

app = QApplication(sys.argv)
register_cjk_fonts()
albums = json.load(open(SB / "cd_albums.json", encoding="utf-8"))
a = next(x for x in albums if x["name"] == sys.argv[1])
ctx = ctx_of(a)
notes = al.LookupNotes()
cands = al.find_candidates(ctx, Fetcher(), True, notes=notes)
al.attach_stores(cands, Fetcher())
print([(c.release.title, c.release.track_count, c.confidence, c.source, c.via) for c in cands], notes.queries[:6])
s = Settings(); s.set("theme", "light")
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.set_language("ja"); theme.apply("light")
win.resize(1920, 1080); win.show(); app.processEvents()
panel = AlbumLookupPanel([(a["name"], a["artist"])], online=True, own_songs=0, original=True)
online_tools._open(win, panel, i18n.tr("Look up album info"))
panel.set_candidates(cands, ctx, i18n.trn("{n} release found. Check it and choose what to take over.", "{n} releases found. Check the best one and choose what to take over.", len(cands)))
for _ in range(20):
    app.processEvents(); time.sleep(0.05)
out = ROOT / "_dev" / "screens" / "CDCAT_lookup_ja.png"
panel.grab().save(str(out)); print("saved", out, panel.size())
os._exit(0)
