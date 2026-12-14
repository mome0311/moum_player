r"""(run4: BC - first track only, genre + CD-Text + barcode candidates)
REAL CD import (Japanese UI) into a fresh sandbox under _dev/sandbox_cd/<run> only. Needs a real audio CD in the drive.
   venv\Scripts\python.exe _dev\real_cd_run3.py run3            default cover, whole disc
   venv\Scripts\python.exe _dev\real_cd_run3.py run3b <png> [n] "Choose image..." with <png>, first n tracks (default all)
 -> _dev/screens/CD_run3*_*.png, _dev/sandbox_cd/<run>/run_result.json"""
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "_dev" / "sandbox_cd"
RUN = sys.argv[1]
PNG = Path(sys.argv[2]) if len(sys.argv) > 2 else None
N_TRACKS = int(sys.argv[3]) if len(sys.argv) > 3 else 0
SB = BASE / RUN
SB.mkdir(parents=True, exist_ok=True)
for _d in ("app_data", "deck_data", "library"):
    (SB / _d).mkdir(exist_ok=True)
if PNG is not None:
    shutil.copyfile(PNG, SB / "chosen.png")
    PNG = SB / "chosen.png"
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "app_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "library")
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ.pop("QT_QPA_PLATFORM", None)

from moum_player import paths  # noqa: E402


def inside(p) -> bool:
    return BASE.resolve() in Path(p).resolve().parents


assert inside(paths.app_data_dir()) and inside(paths.deck_app_data_dir()) and inside(paths.default_music_dir())

from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402

from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

app = QApplication(sys.argv)
theme.load_fonts()
settings = Settings()
assert inside(settings.path)
settings.set("deck_register", False)
settings.set("online_lookup", True)
settings.set("language", "ja")
settings.set("import_dest", "")
settings.save()
i18n.set_language("ja")
theme.apply(settings.get("theme"))
theme.install(app)
win = MainWindow(settings, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
assert inside(win.import_dest()), win.import_dest()
assert settings.get("cd_import_format") == "aiff" and settings.get("cd_import_secure")
win.resize(1200, 800)
win.show()
OUT = ROOT / "_dev" / "screens"
T0 = time.time()


def pump(cond, timeout=60.0):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.03)
    app.processEvents()
    return cond()


w = win.open_cd_import()
w.resize(900, 780)
assert pump(lambda: w.state in ("ready", "idle"), 90), w.state
pump(lambda: w.cover_state in ("ok", "failed", "absent"), 90)
app.processEvents()
tag = RUN
if PNG is None:
    w.grab().save(str(OUT / "BC_cd_candidates_ja.png"))
    for r in w.rows[1:]:
        r.include.setChecked(False)                  # rip track 1 only
rel = w.releases[w.rel_index]
cands = [{"kind": c.kind, "title": c.title, "url": c.full_url, "bytes": len(c.full or b""),
          "sha1": hashlib.sha1(c.full or b"").hexdigest()} for c in w.cands]
info = {"state": w.state, "toc_audio_tracks": len(w.toc.audio_tracks) if w.toc else 0,
        "n_releases": len(w.releases), "release_mbid": rel.mbid, "group_mbid": rel.group_mbid,
        "album": w.f_album.text(), "artist": w.f_artist.text(), "year": w.f_year.text(), "label": rel.label,
        "catalog_no": rel.catalog_no, "country": rel.country, "cover_state": w.cover_state,
        "candidates": cands, "selected_index": w.cand_index,
        "toc_seconds": {t.number: t.seconds for t in w.toc.audio_tracks},
        "rows": [(r.number, r.title.text()) for r in w.rows], "genre": w.f_genre.text(), "cdtext": repr(w.cdtext),
        "barcode": rel.barcode, "fmt": w.fmt, "secure": w.secure}
print(json.dumps(info, ensure_ascii=False, indent=1))
chosen_sha = ""
if PNG is not None:
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(PNG), ""))     # the native dialog is not driven
    w.choose_btn.click()
    pump(lambda: False, 0.5)
    assert w.cands[w.cand_index].kind == "file"
    chosen_sha = hashlib.sha1(w.cover).hexdigest()
    info["chosen_sha1"] = chosen_sha
    info["file_sha1"] = hashlib.sha1(PNG.read_bytes()).hexdigest()
    if N_TRACKS:
        for r in w.rows[N_TRACKS:]:
            r.include.setChecked(False)
    w.grab().save(str(OUT / f"CD_{tag}_chosen.png"))
else:
    chosen_sha = hashlib.sha1(w.cover).hexdigest() if w.cover else ""
info["embedded_expected_sha1"] = chosen_sha
T1 = time.time()
w.start()
t0 = time.time()
shot_mid = False
while w.state == "ripping" and time.time() - t0 < 2400:
    app.processEvents()
    time.sleep(0.05)
    if not shot_mid and w.bar.frac > 0.4:
        w.grab().save(str(OUT / f"CD_{tag}_ripping.png"))
        shot_mid = True
app.processEvents()
w.grab().save(str(OUT / f"CD_{tag}_done.png"))
res = w.result
out = {"info": info, "rip_seconds": res.seconds if res else None, "total_seconds": time.time() - T0,
       "status": w.status.text(),
       "tracks": [{"n": t.number, "status": t.status, "error": t.error, "path": str(getattr(t, "path", "")),
                   "rereads": t.report.rereads, "unreadable": len(t.report.unreadable),
                   "unverified": t.report.unverified} for t in (res.tracks if res else [])],
       "aborted": res.aborted if res else "", "cancelled": res.cancelled if res else None}
(SB / "run_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1))
w.close()
win.close()
app.processEvents()
