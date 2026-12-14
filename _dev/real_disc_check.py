r"""REAL check of the disc fields / "2 discs" / candidate cards / cover sizes, SANDBOX ONLY (_dev/sandbox_brat_remix):
music/ is restored from before/music and app_data + deck_data are reset first. Real MusicBrainz / iTunes / Deezer / CAA
through the app's Fetcher (generic User-Agent).
   venv\Scripts\python.exe -X utf8 _dev\real_disc_check.py
 -> _dev/screens/D4_candidates_ja.png, D4_edit_disc_ja.png, D4_album_hero_ja.png, D4_cover_sizes_ja.png"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "_dev" / "sandbox_brat_remix"
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(BASE / "app_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(BASE / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(BASE / "music")
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ.pop("QT_QPA_PLATFORM", None)

from moum_player import paths  # noqa: E402


def inside(p) -> bool:
    return BASE.resolve() in Path(p).resolve().parents


assert inside(paths.app_data_dir()) and inside(paths.deck_app_data_dir()) and inside(paths.default_music_dir())
# restore the pristine copies and reset the sandbox's own data (never anything outside _dev/sandbox_brat_remix)
for d in ("music", "app_data", "deck_data"):
    assert inside(BASE / d / "x")
    shutil.rmtree(BASE / d, ignore_errors=True)
shutil.copytree(BASE / "before" / "music", BASE / "music")
(BASE / "app_data").mkdir()
(BASE / "deck_data").mkdir()

import soundfile as sf  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library import cover_fetch  # noqa: E402
from moum_player.library import tag_writer as tw  # noqa: E402
from moum_player.library.cache import album_key  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402
from synth import make_deck_db  # noqa: E402

files = sorted((BASE / "music").rglob("*.aiff"))
rows = []
for p in files:
    v = tw.read_values(p)
    rows.append({"rel_path": str(p), "title": v["title"], "artist": v["artist"], "album": v["album"],
                 "duration_sec": sf.info(str(p)).duration, "track_number": v["track_no"] or None,
                 "disc_number": v["disc_no"] or None, "file_format": "aiff"})
make_deck_db(paths.default_deck_db_path(), rows)
assert inside(paths.default_deck_db_path())

app = QApplication(sys.argv)
theme.load_fonts()
settings = Settings()
assert inside(settings.path)
for k, v in (("online_lookup", True), ("write_tags", True), ("language", "ja"), ("theme", "light")):
    settings.set(k, v)
settings.save()
i18n.set_language("ja")
theme.apply("light")
theme.install(app)
win = MainWindow(settings, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.resize(1920, 1080)
win.show()
OUT = ROOT / "_dev" / "screens"
report = {}


def pump(cond, timeout=90.0):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.03)
    app.processEvents()
    return cond()


def discs():
    a = win.cache.album_by_key(key)
    return [(t.disc_number, t.track_number) for t in a.tracks]


pump(lambda: len(win.cache.tracks) == len(rows), 30)
key = album_key(win.cache.tracks[0])
report["before_discs"] = sorted(set(d for d, _n in discs()), key=lambda x: x or 0)

# 1. the lookup: candidates
panel = win.open_album_lookup([key])
pump(lambda: win._online_job is None and not panel.busy(), 180)
pump(lambda: False, 1.0)
report["candidates"] = [{"title": c.release.title, "date": c.release.date, "country": c.release.country,
                         "label": c.release.label, "catalog_no": c.release.catalog_no, "barcode": c.release.barcode,
                         "format": c.release.format, "disc_tracks": c.release.disc_tracks, "status": c.release.status,
                         "mbid": c.release.mbid, "identical_collapsed": c.same_editions, "score": round(c.score, 2)}
                        for c in panel.cands]
report["lookup_status"] = panel.bar.status.text()
panel.grab().save(str(OUT / "D4_candidates_ja.png"))
print("panel size", panel.size().width(), panel.size().height())
d = panel.diff
report["diff_disc_fields"] = [(Path(td.local.path).name, f.key, str(f.current), str(f.proposed), f.ticked)
                              for td in d.tracks for f in td.fields if f.key == "disc_no"][:4]
report["catalog_proposal"] = [(f.key, f.current, f.proposed, f.ticked) for f in d.album if f.key == "catalog_no"]
# 2. apply with the defaults
panel.apply_btn.click()
pump(lambda: win.overlay is None and win._online_job is None, 240)
pump(lambda: False, 1.5)
report["after_apply_discs"] = sorted(set(d for d, _n in discs()), key=lambda x: x or 0)
print(json.dumps(report, ensure_ascii=False, indent=1))

# 3. Edit properties on a disc-2 song
a = win.cache.album_by_key(key)
t2 = next((t for t in a.tracks if t.disc_number == 2), None)
report["disc2_song"] = t2.title if t2 else None
if t2 is None:
    t2 = a.tracks[-1]
win.edit_track(t2)
pump(lambda: False, 0.5)
ep = win.overlay.panel
print("edit fields:", {k: e.text() for k, e in ep.fields.items() if k.startswith("disc")})
ep.grab().save(str(OUT / "D4_edit_disc_ja.png"))
print("edit panel size", ep.size().width(), ep.size().height())

# 4. change the disc number through the dialog, watch the sections, then undo (Edit > Undo tag writes)
heads_before = dict(win.album_pane.tmodel.disc_heads) if hasattr(win, "album_pane") else {}
win.open_album(key)
pump(lambda: False, 1.0)
heads_before = dict(win.album_pane.tmodel.disc_heads)
n_disc1_before = sum(1 for t in win.cache.album_by_key(key).tracks if (t.disc_number or 1) == 1)
win.edit_track(t2)
ep = win.overlay.panel
ep.fields["disc_no"].setText("1")
ep.tags.setChecked(True)
ep.save_btn.click()
win.wait_jobs()
pump(lambda: False, 1.0)
heads_after = dict(win.album_pane.tmodel.disc_heads)
n_disc1_after = sum(1 for t in win.cache.album_by_key(key).tracks if (t.disc_number or 1) == 1)
report["section_move"] = {"disc1_songs": [n_disc1_before, n_disc1_after], "heads": [heads_before, heads_after],
                          "file_disc_no": tw.read_values(t2.path)["disc_no"], "song_disc": t2.disc_number}
u = win.open_undo_tags()
u.batch_chosen.emit(0)
win.wait_jobs()
pump(lambda: u.state == "preview", 30)
u.restore_btn.click()
win.wait_jobs()
pump(lambda: u.state == "result", 30)
u.cancel_btn.click()
pump(lambda: False, 1.0)
n_disc1_undo = sum(1 for t in win.cache.album_by_key(key).tracks if (t.disc_number or 1) == 1)
report["undo"] = {"disc1_songs": n_disc1_undo, "song_disc": t2.disc_number, "file_disc_no": tw.read_values(t2.path)["disc_no"],
                  "heads": dict(win.album_pane.tmodel.disc_heads)}

# 5. the album page with "2枚組"
win.open_album(key)
pump(lambda: False, 1.5)
report["hero_meta"] = win.page.album.hero.meta.text()
win.grab().save(str(OUT / "D4_album_hero_ja.png"))

# 6. cover re-find with sizes
cp = win.open_find_covers([key])
pump(lambda: win._online_job is None and not cp.busy(), 180)
pump(lambda: False, 1.5)
row = cp.rows[0]
report["covers"] = {"current_size": row.need.current_size, "better": row.need.better,
                    "candidates": [{"kind": t.cand.kind, "source": t.cand.source, "title": t.cand.title, "size": t.cand.size,
                                    "approx": t.cand.size_approx, "better": t.better, "picked": t.isChecked()}
                                   for t in row.thumbs],
                    "skip_checked": row.skip.isChecked(), "status": cp.bar.status.text()}
cp.grab().save(str(OUT / "D4_cover_sizes_ja.png"))
print("cover panel size", cp.size().width(), cp.size().height())
print(json.dumps(report, ensure_ascii=False, indent=1, default=str))
(BASE / "d4_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
win.close()
app.processEvents()
