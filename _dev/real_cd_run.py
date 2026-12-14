r"""REAL CD import into the sandbox _dev/sandbox_cd only (needs a real audio CD in the drive; not offscreen).
   venv\Scripts\python.exe _dev\real_cd_run.py  -> _dev/screens/CD_real_*.png, _dev/sandbox_cd/run_result.json"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "_dev" / "sandbox_cd"
SB = BASE / sys.argv[1] if len(sys.argv) > 1 else BASE      # a sub-run folder inside the sandbox
SB.mkdir(parents=True, exist_ok=True)
for _d in ("app_data", "deck_data", "library"):
    (SB / _d).mkdir(exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "app_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "library")
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ.pop("QT_QPA_PLATFORM", None)

from moum_player import paths  # noqa: E402


def inside(p) -> bool:
    return BASE.resolve() in Path(p).resolve().parents or Path(p).resolve() == BASE.resolve()


assert inside(paths.app_data_dir()), paths.app_data_dir()
assert inside(paths.deck_app_data_dir()), paths.deck_app_data_dir()
assert inside(paths.default_music_dir()), paths.default_music_dir()

from PySide6.QtWidgets import QApplication  # noqa: E402

from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

app = QApplication(sys.argv)
theme.load_fonts()
settings = Settings()
assert inside(settings.path), settings.path
settings.set("deck_register", False)
settings.set("online_lookup", True)
settings.set("language", "en")
settings.set("import_dest", "")
settings.save()
i18n.set_language("en")
theme.apply(settings.get("theme"))
theme.install(app)
win = MainWindow(settings, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
assert inside(win.import_dest()), win.import_dest()
assert not settings.get("deck_register") and settings.get("cd_import_format") == "aiff"
assert settings.get("cd_import_secure") and not settings.get("cd_import_eject")
win.resize(1200, 800)
win.show()
OUT = ROOT / "_dev" / "screens"


def pump(cond, timeout=60.0):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.03)
    app.processEvents()
    return cond()


w = win.open_cd_import()
w.resize(900, 760)
assert pump(lambda: w.state in ("ready", "idle"), 90), w.state
pump(lambda: w.cover is not None, 60)
assert w.cover is not None, "cover did not load"
app.processEvents()
w.grab().save(str(OUT / "CD_real_found.png"))
info = {"state": w.state, "n_releases": len(w.releases), "rel_index": w.rel_index, "album": w.f_album.text(),
        "artist": w.f_artist.text(), "year": w.f_year.text(), "cover": w.cover is not None,
        "rows": [(r.number, r.title.text(), r.include.isChecked(), r.audio_ok) for r in w.rows],
        "fmt": w.fmt, "secure": w.secure, "eject": w.eject, "releases": [r.summary() for r in w.releases],
        "status_text": w.disc_status.text() if hasattr(w, "disc_status") else ""}
print(json.dumps(info, ensure_ascii=False, indent=1))
w.start()
shot_mid = False
t0 = time.time()
while w.state == "ripping" and time.time() - t0 < 1800:
    app.processEvents()
    time.sleep(0.05)
    if not shot_mid and w.bar.frac > 0.4:
        w.grab().save(str(OUT / "CD_real_ripping.png"))
        shot_mid = True
app.processEvents()
w.grab().save(str(OUT / "CD_real_done.png"))
res = w.result
out = {"info": info, "rip_seconds": res.seconds if res else None, "status": w.status.text(),
       "tracks": [{"n": t.number, "status": t.status, "error": t.error, "path": getattr(t, "path", ""),
                   "rereads": t.report.rereads, "unreadable": len(t.report.unreadable),
                   "unverified": t.report.unverified} for t in (res.tracks if res else [])],
       "aborted": res.aborted if res else "", "cancelled": res.cancelled if res else None}
(SB / "run_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1))
w.close()
win.close()
app.processEvents()
