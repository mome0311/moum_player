r"""(run5: B7 - AccurateRip, offset detection, sibling-edition covers, whole disc)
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



from PySide6.QtGui import QImage  # noqa: E402

CANDS = OUT / "B7_real_cands"
CANDS.mkdir(parents=True, exist_ok=True)
w = win.open_cd_import()
w.resize(940, 800)
assert pump(lambda: w.state in ("ready", "idle"), 90), w.state
pump(lambda: w.cover_state in ("ok", "failed", "absent"), 120)
app.processEvents()
w.grab().save(str(OUT / "B7_cd_candidates_ja.png"))
rel = w.releases[w.rel_index]
cands = []
for i, c in enumerate(w.cands):
    img = QImage.fromData(c.full or c.thumb or b"")
    ext = "png" if (c.full or b"")[1:4] == b"PNG" else "jpg"
    fn = f"{i + 1:02d}_{c.kind}.{ext}"
    (CANDS / fn).write_bytes(c.full or c.thumb or b"")
    cands.append({"file": fn, "kind": c.kind, "source": c.source, "label": w._source_label(c), "title": c.title,
                  "artist": c.artist, "year": c.year, "url": c.full_url, "bytes": len(c.full or b""),
                  "px": [img.width(), img.height()], "sha1": hashlib.sha1(c.full or b"").hexdigest()})
info = {"model": w.drive_model, "state": w.state, "release": {"mbid": rel.mbid, "group": rel.group_mbid,
        "title": rel.title, "artist": rel.artist, "barcode": rel.barcode, "country": rel.country,
        "catalog_no": rel.catalog_no, "source": rel.source}, "n_releases": len(w.releases),
        "cover_state": w.cover_state, "candidates": cands, "default_index": w.cand_index,
        "default": cands[w.cand_index] if cands and w.cand_index >= 0 else None}
(CANDS / "candidates.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(info, ensure_ascii=False, indent=1))

# offset detection on the real drive
assert w.f_offset.text() == "0" and not w.offset_known
w.detect_btn.click()
pump(lambda: w.state == "scanning", 5)
pump(lambda: w.state != "scanning", 120)
app.processEvents()
print("DETECT:", w.status.text(), "| offset field:", w.f_offset.text(), "| settings:", settings.get("cd_import_offsets"),
      settings.get("cd_import_offset"))
w.grab().save(str(OUT / "B7_offset_setting_ja.png"))

# the whole disc, secure mode, offset applied
assert w.secure and w.verify
T1 = time.time()
w.start()
shot_mid = False
while w.state == "ripping" and time.time() - T1 < 3000:
    app.processEvents()
    time.sleep(0.05)
app.processEvents()
w.grab().save(str(OUT / "B7_accuraterip_done_ja.png"))
res = w.result
out = {"info": info, "offset": w.offset, "rip_seconds": res.seconds if res else None, "status": w.status.text(),
       "ar_state": res.ar_state if res else "",
       "tracks": [{"n": t.number, "status": t.status, "error": t.error, "path": str(t.path),
                   "rereads": t.report.rereads, "unreadable": len(t.report.unreadable), "unverified": t.report.unverified,
                   "crc": [f"{x:08x}" for x in t.crc] if t.crc else None,
                   "ar": [t.verdict.status, t.verdict.confidence, t.verdict.version] if t.verdict else None,
                   "row": next((r.status.text() for r in w.rows if r.number == t.number), "")}
                  for t in (res.tracks if res else [])],
       "aborted": res.aborted if res else "", "cancelled": res.cancelled if res else None}
(SB / "run_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1))
w.close()
win.close()
app.processEvents()
