"""library/convert.py: plan / run / apply (files in tmp only; the Recycle Bin is faked)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
import soundfile as sf
from synth import make_deck_db, write_audio

from moum_player.library import convert as C
from moum_player.library import tag_writer as tw
from moum_player.library import transcode as T
from moum_player.library.models import Track
from moum_player.library.player_db import LibRow, Override, PlayerDB, path_key
from platform_marks import windows_only


class Bin:
    """A stand-in for platform.recycle.recycle: really removes the file, remembers it."""

    def __init__(self):
        self.gone: list[str] = []

    def __call__(self, paths):
        for p in paths:
            os.remove(p)
            self.gone.append(p)
        return list(paths), []


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "lib"
    (root / "Artist" / "Album").mkdir(parents=True)
    return root


def _song(root: Path, name: str, own=True, sub="Artist/Album", ext=".wav", tags=True) -> Track:
    p = root / sub / (name + ext)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_audio(p, 8000, kind="sine")
    if tags:
        tw.write_tags(p, {"title": name, "artist": "Artist", "album": "Album", "year": 2020, "track_no": 1})
    return Track(id=1, path=str(p), title=name, artist="Artist", album="Album", file_format=ext.lstrip("."), own=own)


def _db(tmp_path, tracks) -> PlayerDB:
    db = PlayerDB(tmp_path / "pl.db")
    db.add_library([LibRow(path=t.path, title=t.title, artist="Artist", album="Album", file_format="wav",
                           added_at="2020-01-01T00:00:00") for t in tracks if t.own])
    return db


def test_plan_reasons(tmp_path, lib):
    a = _song(lib, "a")
    same = _song(lib, "b", ext=".aiff")
    missing = Track(id=3, path=str(lib / "nope.wav"), file_format="wav")
    ogg = Track(id=4, path=str(lib / "x.wma"), file_format="wma")
    (lib / "x.wma").write_bytes(b"x")
    m4a = Track(id=5, path=str(lib / "y.m4a"), file_format="m4a")
    (lib / "y.m4a").write_bytes(b"x")
    taken = _song(lib, "c")
    (lib / "Artist" / "Album" / "c.aiff").write_bytes(b"x")
    playing = _song(lib, "p")
    rel = Track(id=6, path="Rel/z.wav")
    dup1 = _song(lib, "d")
    dup2 = _song(lib, "d", ext=".flac")
    items = C.plan([a, same, missing, ogg, m4a, taken, playing, rel, dup1, dup2], "aiff", playing=playing.path,
                   ffmpeg=False)
    got = [i.skip for i in items]
    assert got == ["", C.SKIP_SAME, C.SKIP_MISSING, C.SKIP_UNSUPPORTED, C.SKIP_FFMPEG, C.SKIP_EXISTS,
                   C.SKIP_PLAYING, C.SKIP_PATH, "", C.SKIP_DUP]
    assert items[0].dst.endswith("a.aiff")
    assert C.plan([m4a], "aiff", ffmpeg=True)[0].skip == ""


@windows_only
def test_convert_own_song_updates_row_override_play_state(tmp_path, lib):
    t = _song(lib, "own")
    db = _db(tmp_path, [t])
    old_key = path_key(t.path)
    db.save_overrides([Override(path=t.path, title="Edited", price=12.0, added_at="2019-05-05T00:00:00")])
    db.record_play(t.path)
    db.record_play(t.path)
    db.save_resume(t.path, 3.5)
    before = db.library_rows()[0]
    items = C.plan([t], "aiff")
    bin_ = Bin()
    out = C.run(items, "aiff", {"bit_depth": 16}, None, [str(lib)], recycle_fn=bin_)
    assert len(out.done) == 1 and not out.failed and bin_.gone == [t.path]
    new = str(lib / "Artist" / "Album" / "own.aiff")
    assert os.path.exists(new) and not os.path.exists(t.path)
    assert C.apply(db, out.results) == 1
    row = db.library_rows()[0]
    assert row.id == before.id and row.path == new and row.file_format == "aiff"
    assert row.added_at == before.added_at and row.size == os.path.getsize(new)
    ov = db.load_overrides()
    assert old_key not in ov and ov[path_key(new)].title == "Edited" and ov[path_key(new)].price == 12.0
    assert db.play_state(new) == (3.5, 2, db.play_state(new)[2]) and db.play_state(t.path)[1] == 0
    assert tw.read_values(new)["title"] == "own"
    assert sf.info(new).format == "AIFF"


@windows_only
def test_deck_song_records_move_and_leaves_deck_db_alone(tmp_path, lib):
    t = _song(lib, "deck", own=False)
    deck = make_deck_db(tmp_path / "deck.db", [{"rel_path": t.path.replace("\\", "/"), "title": "deck",
                                                "file_format": "wav"}])
    h = hashlib.sha1(deck.read_bytes()).hexdigest()
    db = PlayerDB(tmp_path / "pl.db")
    db.save_overrides([Override(path=t.path, title="Mine")])
    db.record_play(t.path)
    out = C.run(C.plan([t], "flac"), "flac", None, None, [str(lib)], recycle_fn=Bin())
    assert C.apply(db, out.results) == 1
    new = str(lib / "Artist" / "Album" / "deck.flac")
    assert db.pending_moves() == [(t.path, new)]
    assert path_key(new) in db.load_overrides() and db.play_state(new)[1] == 1
    assert hashlib.sha1(deck.read_bytes()).hexdigest() == h


def test_backup_keeps_relative_path(tmp_path, lib):
    t = _song(lib, "bk", sub="Artist/Album")
    backup = tmp_path / "backup"
    out = C.run(C.plan([t], "aiff"), "aiff", None, str(backup), [str(lib)])
    r = out.results[0]
    assert r.ok and r.backup == str(backup / "Artist" / "Album" / "bk.wav")
    assert os.path.exists(r.backup) and not os.path.exists(t.path)


def test_backup_unique_name(tmp_path, lib):
    t = _song(lib, "u")
    backup = tmp_path / "backup"
    (backup / "Artist" / "Album").mkdir(parents=True)
    (backup / "Artist" / "Album" / "u.wav").write_bytes(b"older backup")
    out = C.run(C.plan([t], "aiff"), "aiff", None, str(backup), [str(lib)])
    assert out.results[0].ok and out.results[0].backup.endswith("u (2).wav")
    assert (backup / "Artist" / "Album" / "u.wav").read_bytes() == b"older backup"


def test_backup_folder_inside_library_refused(tmp_path, lib):
    t = _song(lib, "in")
    for bad in (str(lib / "backup"), str(lib), str(tmp_path), ""):
        assert C.backup_problem(bad, [str(lib)])
        with pytest.raises(T.TranscodeError):
            C.run(C.plan([t], "aiff"), "aiff", None, bad, [str(lib)])
    assert os.path.exists(t.path)
    assert C.backup_problem(str(tmp_path / "elsewhere"), [str(lib)]) == ""
    assert C.backup_problem("relative/dir", [str(lib)])


def test_song_outside_library_backs_up_with_whole_path(tmp_path, lib):
    other = tmp_path / "elsewhere"
    t = _song(other, "o", sub="x/y")
    target = C.backup_target(t.path, str(tmp_path / "backup"), [str(lib)])
    assert target.startswith(str(tmp_path / "backup")) and target.endswith(os.path.join("x", "y", "o.wav"))
    assert str(other.name) in target


def test_failed_backup_leaves_song_untouched(tmp_path, lib, monkeypatch):
    t = _song(lib, "f")
    monkeypatch.setattr(C.shutil, "move", lambda *a, **k: (_ for _ in ()).throw(PermissionError("denied")))
    out = C.run(C.plan([t], "aiff"), "aiff", None, str(tmp_path / "backup"), [str(lib)])
    assert not out.results[0].ok and "backup" in out.results[0].error
    assert os.path.exists(t.path) and not os.path.exists(str(lib / "Artist" / "Album" / "f.aiff"))


def test_cancel_midway_keeps_finished_ones_consistent(tmp_path, lib):
    ts = [_song(lib, f"s{i}") for i in range(4)]
    db = _db(tmp_path, ts)
    seen = {"n": 0}

    def cancel():                       # stop once two files are finished
        return seen["n"] >= 2

    def progress(i, n):
        seen["n"] = i
    out = C.run(C.plan(ts, "aiff"), "aiff", None, str(tmp_path / "bk"), [str(lib)], cancel=cancel, progress=progress)
    assert out.cancelled and len(out.done) == 2
    C.apply(db, out.results)
    rows = {Path(r.path).name: r for r in db.library_rows()}
    assert set(rows) == {"s0.aiff", "s1.aiff", "s2.wav", "s3.wav"}
    assert all(os.path.exists(r.path) for r in rows.values())
    assert [n for n in os.listdir(lib / "Artist" / "Album") if n.startswith(".")] == []


@windows_only
def test_encode_failure_is_reported_and_others_continue(tmp_path, lib):
    bad = _song(lib, "bad")
    Path(bad.path).write_bytes(b"not audio at all")
    good = _song(lib, "good")
    out = C.run(C.plan([bad, good], "aiff"), "aiff", None, None, [str(lib)], recycle_fn=Bin())
    assert [r.ok for r in out.results] == [False, True] and out.results[0].error
    assert os.path.exists(bad.path)


def test_apply_failure_can_be_rolled_back(tmp_path, lib):
    t = _song(lib, "rb")
    out = C.run(C.plan([t], "aiff"), "aiff", None, str(tmp_path / "bk"), [str(lib)])
    assert C.rollback(out.results) == []
    assert os.path.exists(t.path) and not os.path.exists(out.results[0].item.dst)


def test_plan_skips_targets_the_library_has_and_run_never_overwrites(tmp_path, lib):
    t = _song(lib, "q")
    dst = str(lib / "Artist" / "Album" / "q.aiff")
    assert C.plan([t], "aiff", taken={path_key(dst)})[0].skip == C.SKIP_EXISTS
    items = C.plan([t], "aiff")
    Path(dst).write_bytes(b"someone else's file")          # appears after the preview
    out = C.run(items, "aiff", None, str(tmp_path / "bk"), [str(lib)])
    assert not out.results[0].ok and Path(dst).read_bytes() == b"someone else's file" and os.path.exists(t.path)
