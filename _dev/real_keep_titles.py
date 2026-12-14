r"""REAL album re-lookup against MusicBrainz, SANDBOX ONLY (_dev/sandbox_brat_remix). Restore music/ from before/music and
reset app_data before running. Applies with the DEFAULT ticks and reads the files back.
   venv\Scripts\python.exe -X utf8 _dev\real_keep_titles.py"""
import json
import os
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

import soundfile as sf  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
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
                 "duration_sec": sf.info(str(p)).duration, "track_number": v["track_no"] or None, "disc_number": v["disc_no"] or None, "file_format": "aiff"})
make_deck_db(paths.default_deck_db_path(), rows)
assert inside(paths.default_deck_db_path())
before = {p.name: {k: v for k, v in tw.read_values(p).items() if k != "cover_sha"} for p in files}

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


def pump(cond, timeout=90.0):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.03)
    app.processEvents()
    return cond()


pump(lambda: len(win.cache.tracks) == len(rows), 30)
key = album_key(win.cache.tracks[0])
panel = win.open_album_lookup([key])
pump(lambda: win._online_job is None and not panel.busy(), 180)
print("status:", panel.bar.status.text(), "| candidates:",
      [(c.release.title, c.release.artist, c.release.track_count, c.release.mbid, round(c.score, 2)) for c in panel.cands])
d = panel.diff
print("sources:", d.sources, "default source:", d.source, "| seg:", panel.source_seg.current if panel.source_seg else None)
print("album fields:", [(f.key, f.current, f.proposed, f.ticked) for f in d.album])
tf = [(f.current, f.proposed, f.ticked) for td in d.tracks for f in td.fields if f.key == "title"]
print("DEFAULT source title rows:", len(tf), "ticked:", sum(1 for t in tf if t[2]))
print("no-match tracks:", [Path(td.local.path).name for td in d.tracks if td.mb is None])
pump(lambda: False, 1.0)
panel.grab().save(str(OUT / "KT_title_source_ja.png"))
print("panel size:", panel.size().width(), panel.size().height())
from PySide6.QtWidgets import QLabel  # noqa: E402

panel.source_seg._pick("musicbrainz")
pump(lambda: False, 0.8)
tf = [(f.current, f.proposed, f.ticked) for td in panel.diff.tracks for f in td.fields if f.key == "title"]
print("MUSICBRAINZ source title rows:", len(tf), "ticked:", sum(1 for t in tf if t[2]), tf[:3])
sc = panel.scroll
hint = next((w for w in panel.diff_box.findChildren(QLabel) if "ファイルにある曲名" in w.text()), None)
print("hint shown:", hint is not None)
if hint is not None:
    sc.verticalScrollBar().setValue(max(0, hint.mapTo(panel.diff_box, hint.rect().topLeft()).y() - 120))
pump(lambda: False, 0.5)
panel.grab().save(str(OUT / "KT_lookup_keep_titles_ja.png"))
panel.source_seg._pick("itunes")
pump(lambda: False, 0.5)
panel.write_tags.setChecked(True)
panel.apply_btn.click()
pump(lambda: win.overlay is None and win._online_job is None, 240)
pump(lambda: False, 1.5)
after = {p.name: {k: v for k, v in tw.read_values(p).items() if k != "cover_sha"} for p in files}
res = {"title_changed": [n for n in before if before[n]["title"] != after[n]["title"]],
       "artist_changed": [n for n in before if before[n]["artist"] != after[n]["artist"]],
       "samples": {n: {k: after[n][k] for k in ("title", "artist", "album", "album_artist", "year", "genre", "label", "catalog_no",
                                                "track_no", "track_total", "disc_no", "disc_total", "mb_release_id",
                                                "mb_group_id", "barcode")} for n in list(after)[:3] + list(after)[-3:]}}
print(json.dumps(res, ensure_ascii=False, indent=1))
(BASE / "after_keep_titles.json").write_text(json.dumps(after, ensure_ascii=False, indent=1), encoding="utf-8")
win.open_album(album_key(win.cache.tracks[0]))
pump(lambda: False, 2.0)
win.grab().save(str(OUT / "KT_album_after_ja.png"))
win.close()
app.processEvents()
