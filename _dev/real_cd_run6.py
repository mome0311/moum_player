r"""(run6) REAL CD import (Japanese UI) into a fresh sandbox under _dev/sandbox_cd/run6 only.
Needs the Charli xcx "brat" Japan CD in the drive. Rips tracks 1-2 only. Prints the 16 titles that would be imported.
   venv\Scripts\python.exe -X utf8 _dev\real_cd_run6.py
 -> _dev/screens/ML_cd_original_titles_ja.png, _dev/sandbox_cd/run6/run_result.json"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "_dev" / "sandbox_cd"
SB = BASE / "run6"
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
    return BASE.resolve() in Path(p).resolve().parents


assert inside(paths.app_data_dir()) and inside(paths.deck_app_data_dir()) and inside(paths.default_music_dir())

from PySide6.QtWidgets import QApplication  # noqa: E402

from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library import tag_writer  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

app = QApplication(sys.argv)
theme.load_fonts()
settings = Settings()
assert inside(settings.path)
settings.set("deck_register", False)
settings.set("online_lookup", True)
settings.set("cd_import_accuraterip", False)
settings.set("language", "ja")
settings.set("import_dest", "")
settings.save()
i18n.set_language("ja")
theme.apply(settings.get("theme"))
theme.install(app)
win = MainWindow(settings, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
assert inside(win.import_dest()), win.import_dest()
win.resize(1200, 900)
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
w.resize(960, 980)
assert pump(lambda: w.state in ("ready", "idle"), 90), w.state
pump(lambda: w.cover_state in ("ok", "failed", "absent"), 120)
app.processEvents()
rel = w.releases[w.rel_index]
raw = (w.lookup.data or {}).get("releases", [{}])[0] if w.lookup else {}
raw_tracks = [t for m in raw.get("media", []) for t in m.get("tracks", [])]
rows = []
for i, r in enumerate(w.rows):
    rt = raw_tracks[i] if i < len(raw_tracks) else {}
    rows.append({"n": r.number, "title": r.title.text(), "artist": r.artist.text(),
                 "mb_track_title": rt.get("title"), "mb_recording_title": (rt.get("recording") or {}).get("title"),
                 "mb_credit": [c.get("name") for c in rt.get("artist-credit", [])]})
info = {"album": w.f_album.text(), "album_artist": w.f_artist.text(), "year": w.f_year.text(), "genre": w.f_genre.text(),
        "mb_release_title": raw.get("title"), "mb_group_title": (raw.get("release-group") or {}).get("title"),
        "mb_release_credit": [c.get("name") for c in raw.get("artist-credit", [])],
        "mbid": rel.mbid, "group": rel.group_mbid, "barcode": rel.barcode, "catalog_no": rel.catalog_no,
        "rows": rows}
print(json.dumps(info, ensure_ascii=False, indent=1))
w.grab().save(str(OUT / "ML_cd_original_titles_ja.png"))

# rip tracks 1 and 2 only
for r in w.rows:
    r.include.setChecked(r.number in (1, 2))
w.start()
t0 = time.time()
while w.state == "ripping" and time.time() - t0 < 1200:
    app.processEvents()
    time.sleep(0.05)
app.processEvents()
res = w.result
files = [t.path for t in (res.done if res else [])]
tags = []
for p in files:
    v = tag_writer.read_values(p)
    tags.append({"file": str(Path(p).relative_to(SB)), **{k: v[k] for k in (
        "title", "artist", "album", "album_artist", "year", "genre", "track_no", "track_total", "disc_no", "label",
        "catalog_no", "compilation", "mb_release_id", "mb_group_id", "barcode")}})
print("STATUS:", w.status.text())
print(json.dumps(tags, ensure_ascii=False, indent=1))
(SB / "run_result.json").write_text(json.dumps({"info": info, "status": w.status.text(), "files": tags},
                                               ensure_ascii=False, indent=1), encoding="utf-8")
w.close()
win.close()
app.processEvents()
