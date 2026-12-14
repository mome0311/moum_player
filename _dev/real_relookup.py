r"""REAL album re-lookup against MusicBrainz (Japanese UI), in the sandbox library _dev/sandbox_relookup only.
Library: copies of the run6 rip (tracks 1-2 of the brat Japan CD) with katakana album / title tags and no MusicBrainz ids,
plus two synthetic "bought online" files (generated tone audio, partial tags). Nothing outside _dev/sandbox_relookup is used.
   venv\Scripts\python.exe -X utf8 _dev\real_relookup.py
 -> _dev/screens/ML_relookup_candidates_ja.png, ML_relookup_applied_ja.png, ML_settings_ja.png"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "_dev" / "sandbox_relookup"
RUN6 = ROOT / "_dev" / "sandbox_cd" / "run6"
if BASE.exists():
    shutil.rmtree(BASE)
for d in ("app_data", "deck_data", "library", "music/ripped", "music/bought"):
    (BASE / d).mkdir(parents=True, exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(BASE / "app_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(BASE / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(BASE / "library")
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ.pop("QT_QPA_PLATFORM", None)

from moum_player import paths  # noqa: E402


def inside(p) -> bool:
    return BASE.resolve() in Path(p).resolve().parents


assert inside(paths.app_data_dir()) and inside(paths.deck_app_data_dir()) and inside(paths.default_music_dir())

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library import tag_writer as tw  # noqa: E402
from moum_player.library.cache import album_key  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, online_tools, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402
from synth import make_deck_db  # noqa: E402

# ---- the sandbox library ----------------------------------------------------------------------------------------------
res6 = json.loads((RUN6 / "run_result.json").read_text(encoding="utf-8"))
info = res6["info"]
tracks = []
for i, f in enumerate(sorted((RUN6 / "library").rglob("*.aiff"))):
    dst = BASE / "music" / "ripped" / f"{i + 1:02d}.aiff"
    shutil.copyfile(f, dst)
    row = info["rows"][i]
    # katakana the way a Japanese edition has it, and nothing else: no ids, no year / genre / label
    tw.write_tags(dst, {"title": row["mb_track_title"], "artist": row["mb_credit"][0] if row["mb_credit"] else "",
                        "album": info["mb_release_title"], "album_artist": "", "genre": "", "year": 0, "label": "",
                        "catalog_no": "", "mb_release_id": "", "mb_group_id": "", "barcode": "", "track_total": 0,
                        "disc_no": 0, "disc_total": 0})
    tracks.append(dst)
rate = 44100
bought = []
for i, (title, secs) in enumerate((("Out of My Head", 3.0), ("Delicious", 3.5))):
    p = BASE / "music" / "bought" / f"{title}.flac"
    t = np.arange(int(rate * secs)) / rate
    sf.write(str(p), (0.1 * np.sin(2 * np.pi * (330 + 110 * i) * t)).astype("float32"), rate, format="FLAC")
    tw.write_tags(p, {"title": title, "artist": "Charli XCX", "album": "Pop 2"})        # no year, no track numbers
    bought.append(p)
rows = []
for p in tracks + bought:
    v = tw.read_values(p)
    d = sf.info(str(p)).duration
    rows.append({"rel_path": str(p), "title": v["title"], "artist": v["artist"], "album": v["album"], "duration_sec": d,
                 "track_number": v["track_no"] or None, "file_format": p.suffix.lstrip(".")})
make_deck_db(paths.default_deck_db_path(), rows)
assert inside(paths.default_deck_db_path())

app = QApplication(sys.argv)
theme.load_fonts()
settings = Settings()
assert inside(settings.path)
settings.set("online_lookup", True)
settings.set("write_tags", True)
settings.set("language", "ja")
settings.save()
i18n.set_language("ja")
theme.apply(settings.get("theme"))
theme.install(app)
win = MainWindow(settings, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.resize(1320, 980)
win.show()
OUT = ROOT / "_dev" / "screens"


def pump(cond, timeout=90.0):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.03)
    app.processEvents()
    return cond()


pump(lambda: len(win.cache.tracks) == len(rows), 30)
print("library:", [(t.album, t.title) for t in win.cache.tracks])


def lib_state(album=None):
    return sorted(((t.track_number or 0, t.title, t.artist, t.album, t.album_artist, t.year, t.genre, t.label, t.catalog_no)
                   for t in win.cache.tracks if album is None or t.album == album), key=lambda x: (x[3], x[0], x[1]))


def file_state(paths_):
    return [{k: v for k, v in tw.read_values(p).items() if k != "cover_sha"} for p in paths_]


def lookup(album_name, shot=None, apply=True):
    key = album_key(next(t for t in win.cache.tracks if t.album == album_name))
    panel = win.open_album_lookup([key])
    pump(lambda: win._online_job is None and not panel.busy(), 120)
    out = {"album": album_name, "status": panel.bar.status.text(),
           "candidates": [{"title": c.release.title, "mb_title": c.release.mb_title, "artist": c.release.artist,
                           "year": c.release.year, "country": c.release.country, "label": c.release.label,
                           "catalog_no": c.release.catalog_no, "format": c.release.format, "tracks": c.release.track_count,
                           "mbid": c.release.mbid, "score": round(c.score, 2), "exact": c.exact} for c in panel.cands],
           "chosen": panel.chosen()}
    if panel.diff is not None:
        out["album_fields"] = [(f.key, f.current, f.proposed, f.ticked) for f in panel.diff.album]
        out["tracks"] = [{"file": Path(td.local.path).name, "mb": (td.mb.title if td.mb else None),
                          "fields": [(f.key, al_show(f.current), al_show(f.proposed), f.ticked) for f in td.fields]}
                         for td in panel.diff.tracks]
    if shot:
        win.grab().save(str(OUT / shot))
    return panel, out


from moum_player.library.album_lookup import show as al_show  # noqa: E402

# 1. the katakana album: find it, show the candidates, apply, undo
before_lib = lib_state()
before_files = file_state(tracks)
panel, got = lookup("ブラット", "ML_relookup_candidates_ja.png")
print(json.dumps(got, ensure_ascii=False, indent=1))
result = {"lookup_brat": got}
if panel.diff is not None and panel.apply_btn.isEnabled():
    panel.write_tags.setChecked(True)
    panel.apply_btn.click()
    pump(lambda: win.overlay is None and win._online_job is None, 120)
    app.processEvents()
    after_lib, after_files = lib_state(), file_state(tracks)
    print("AFTER APPLY library:", json.dumps(after_lib, ensure_ascii=False))
    print("AFTER APPLY files:", json.dumps([{k: f[k] for k in ("title", "artist", "album", "album_artist", "year", "genre",
                                                              "track_no", "track_total", "label", "catalog_no",
                                                              "mb_release_id", "mb_group_id", "barcode")}
                                            for f in after_files], ensure_ascii=False))
    win.open_album(album_key(next(t for t in win.cache.tracks if t.album == "BRAT")))
    pump(lambda: False, 1.2)
    win.grab().save(str(OUT / "ML_relookup_applied_ja.png"))
    toast_actions = win._toast_args[1]
    print("TOAST:", win._toast_src)
    toast_actions[0][1]()                                      # Undo
    pump(lambda: win.overlay is None and win._online_job is None, 120)
    pump(lambda: False, 1.5)
    undone_lib, undone_files = lib_state(), file_state(tracks)
    same_lib = undone_lib == before_lib
    same_files = all(all(a[k] == b[k] for k in a) for a, b in zip(before_files, undone_files))
    print("UNDO restores library:", same_lib, "| files:", same_files)
    result.update({"after_apply_library": after_lib, "after_undo_library_equal": same_lib,
                   "after_undo_files_equal": same_files})
    # 2. the same, to leave the library applied for the screenshot of the finished state already taken; now the bought files
panel2, got2 = lookup("Pop 2")
print(json.dumps(got2, ensure_ascii=False, indent=1))
result["lookup_pop2"] = got2
win.close_overlay()
# the setting
win.open_settings("online")
pump(lambda: False, 1.0)
win._settings_win.grab().save(str(OUT / "ML_settings_ja.png"))
(BASE / "run_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
win.close_settings_window()
win.close()
app.processEvents()
