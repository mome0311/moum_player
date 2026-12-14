"""library/tag_writer.py on COPIES in tmp only: every format, re-read with mutagen."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import struct
from pathlib import Path

import pytest

pytest.importorskip("mutagen")
import mutagen  # noqa: E402

from moum_player.library import tag_writer as tw  # noqa: E402
from synth import write_audio  # noqa: E402
from platform_marks import not_as_root

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa0\x00\x00\x00\x00IEND\xaeB`\x82")
VALUES = {"title": "ガラスの港 Glass Harbour", "artist": "Neon Tidal", "album_artist": "Various Artists",
          "album": "Low Tide Sessions", "genre": "House", "year": 2021, "track_no": 3, "disc_no": 2,
          "bpm": 126.0, "key": "8A", "label": "Tidal Records", "catalog_no": "TR-007", "compilation": True}


def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def make_m4a(path: Path) -> Path:
    """A tiny structurally valid AAC-in-MP4 file (no encoder needed): ftyp + moov(mvhd, trak) + mdat."""
    mvhd = _box(b"mvhd", struct.pack(">IIIII", 0, 0, 0, 1000, 1000) + b"\x00" * 80)
    mdhd = _box(b"mdhd", struct.pack(">IIIIIHH", 0, 0, 0, 44100, 44100, 0, 0))
    mp4a = struct.pack(">6xH8xHHHHI", 1, 2, 16, 0, 0, 44100 << 16)
    esds = _box(b"esds", b"\x00" * 4 + b"\x03\x19\x00\x00\x00\x04\x11\x40\x15\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
                b"\x00\x05\x02\x12\x10\x06\x01\x02")
    stsd = _box(b"stsd", struct.pack(">II", 0, 1) + _box(b"mp4a", mp4a + esds))
    stbl = _box(b"stbl", stsd)
    minf = _box(b"minf", stbl)
    hdlr = _box(b"hdlr", b"\x00" * 8 + b"soun" + b"\x00" * 13)
    mdia = _box(b"mdia", mdhd + hdlr + minf)
    moov = _box(b"moov", mvhd + _box(b"trak", mdia))
    ftyp = _box(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42isom")
    path.write_bytes(ftyp + moov + _box(b"mdat", b"\x00" * 64))
    return path


def make_file(folder: Path, ext: str) -> Path:
    p = folder / ("song" + ext)
    if ext == ".m4a":
        return make_m4a(p)
    import numpy as np
    import soundfile as sf

    data = (0.1 * np.sin(np.arange(8000) / 20)).astype("float32")
    fmt = {".mp3": "MP3", ".ogg": "OGG", ".flac": "FLAC", ".wav": "WAV", ".aiff": "AIFF"}.get(ext)
    if ext == ".opus":
        try:
            sf.write(str(p), np.tile(data[:, None], (1, 1)), 48000, format="OGG", subtype="OPUS")
        except Exception:  # noqa: BLE001
            pytest.skip("libsndfile cannot write Opus")
        return p
    sf.write(str(p), np.tile(data[:, None], (1, 1)), 44100 if ext != ".ogg" else 44100, format=fmt)
    return p


EXTS = [".mp3", ".m4a", ".flac", ".wav", ".aiff", ".ogg", ".opus"]


@pytest.mark.parametrize("ext", EXTS)
def test_every_field_and_the_cover_round_trip(tmp_path, ext):
    p = make_file(tmp_path, ext)
    assert tw.write_tags(p, VALUES, cover=PNG) is True
    got = tw.read_values(p)
    for k in ("title", "artist", "album_artist", "album", "genre", "year", "track_no", "disc_no", "key", "label",
              "catalog_no", "compilation"):
        assert got[k] == VALUES[k], (ext, k)
    assert abs(got["bpm"] - 126) < 0.5
    assert got["cover_sha"] == hashlib.sha1(PNG).hexdigest()
    # a second identical write changes nothing and does not rewrite the file
    before = (p.stat().st_mtime_ns, p.read_bytes())
    assert tw.write_tags(p, VALUES, cover=PNG) is False
    assert (p.stat().st_mtime_ns, p.read_bytes()) == before
    assert not list(tmp_path.glob(".*moum-tmp*"))               # no temp file left behind


def test_mp3_is_id3v23_utf16_with_a_front_cover(tmp_path):
    from mutagen.id3 import ID3

    p = make_file(tmp_path, ".mp3")
    tw.write_tags(p, VALUES, cover=PNG)
    t = ID3(str(p))
    assert t.version[:2] == (2, 3)
    assert t["TIT2"].encoding == 1 and str(t["TIT2"]) == VALUES["title"]       # UTF-16 (with BOM)
    assert str(t["TRCK"]) == "3" and str(t["TPOS"]) == "2" and str(t["TCMP"]) == "1"
    assert str(t["TKEY"]) == "8A" and str(t["TPUB"]) == "Tidal Records" and str(t["TBPM"]) == "126"
    assert str(t["TXXX:CATALOGNUMBER"]) == "TR-007" and str(t["TDRC"]) == "2021" and b"TYER" in p.read_bytes()
    assert [a.type for a in t.getall("APIC")] == [3]


def test_m4a_uses_itunes_atoms(tmp_path):
    from mutagen.mp4 import MP4

    p = make_file(tmp_path, ".m4a")
    tw.write_tags(p, VALUES, cover=PNG)
    t = MP4(str(p)).tags
    assert t["trkn"] == [(3, 0)] and t["disk"] == [(2, 0)] and t["cpil"] is True and t["tmpo"] == [126]
    assert t["\xa9day"] == ["2021"] and t["aART"] == ["Various Artists"]
    assert bytes(t["----:com.apple.iTunes:LABEL"][0]) == b"Tidal Records"
    assert bytes(t["----:com.apple.iTunes:CATALOGNUMBER"][0]) == b"TR-007"
    assert bytes(t["----:com.apple.iTunes:initialkey"][0]) == b"8A"
    assert len(t["covr"]) == 1


def test_flac_has_vorbis_comments_and_a_front_picture(tmp_path):
    from mutagen.flac import FLAC

    p = make_file(tmp_path, ".flac")
    tw.write_tags(p, VALUES, cover=PNG)
    f = FLAC(str(p))
    assert f["albumartist"] == ["Various Artists"] and f["compilation"] == ["1"] and f["discnumber"] == ["2"]
    assert f["initialkey"] == ["8A"] and f["catalognumber"] == ["TR-007"] and f["label"] == ["Tidal Records"]
    assert [x.type for x in f.pictures] == [3]


@pytest.mark.parametrize("ext", EXTS)
def test_other_tags_audio_and_totals_survive(tmp_path, ext):
    p = make_file(tmp_path, ext)
    # something we do not manage, plus a track total that must be kept
    a = mutagen.File(str(p)) if ext not in (".wav", ".aiff") else None
    if ext in (".wav", ".aiff"):
        from mutagen.aiff import AIFF
        from mutagen.id3 import COMM, TRCK
        from mutagen.wave import WAVE

        a = (WAVE if ext == ".wav" else AIFF)(str(p))
        a.add_tags()
        a.tags.add(COMM(encoding=3, lang="eng", desc="", text=["keep me"]))
        a.tags.add(TRCK(encoding=3, text=["1/9"]))
        a.save()
    elif ext == ".mp3":
        from mutagen.id3 import COMM, TRCK

        a = mutagen.File(str(p))
        a.add_tags()
        a.tags.add(COMM(encoding=3, lang="eng", desc="", text=["keep me"]))
        a.tags.add(TRCK(encoding=3, text=["1/9"]))
        a.save()
    elif ext == ".m4a":
        a.add_tags()
        a.tags["\xa9cmt"] = ["keep me"]
        a.tags["trkn"] = [(1, 9)]
        a.save()
    else:
        a.add_tags() if a.tags is None else None
        a.tags["comment"] = ["keep me"]
        a.tags["tracknumber"] = ["1"]
        a.tags["tracktotal"] = ["9"]
        a.save()
    audio_before = _audio_signature(p)
    tw.write_tags(p, {"title": "T", "track_no": 4})
    got = tw.read_values(p)
    assert got["title"] == "T" and got["track_no"] == 4 and got["track_total"] == 9
    assert _audio_signature(p) == audio_before
    raw = mutagen.File(str(p))
    flat = repr(dict(raw.tags.items())) if hasattr(raw.tags, "items") else ""
    assert "keep me" in flat


def _audio_signature(p: Path):
    a = mutagen.File(str(p))
    return round(a.info.length, 3), a.info.sample_rate if hasattr(a.info, "sample_rate") else None


def test_pcm_samples_are_identical_after_writing(tmp_path):
    import soundfile as sf

    for ext in (".wav", ".aiff", ".flac"):
        p = write_audio(tmp_path / ("a" + ext), 4000, 8000, kind="sine", subtype="PCM_16")
        before, _ = sf.read(str(p), dtype="int16")
        tw.write_tags(p, VALUES, cover=PNG)
        after, _ = sf.read(str(p), dtype="int16")
        assert (before == after).all(), ext


def test_empty_value_removes_only_that_tag(tmp_path):
    p = make_file(tmp_path, ".mp3")
    tw.write_tags(p, {"title": "T", "genre": "House", "year": 2020})
    tw.write_tags(p, {"genre": "", "year": None})
    got = tw.read_values(p)
    assert got["genre"] == "" and got["year"] == 0 and got["title"] == "T"


@not_as_root
def test_errors_are_clear_and_leave_the_file_alone(tmp_path):
    p = make_file(tmp_path, ".wav")
    ro = tmp_path / "ro.wav"
    ro.write_bytes(p.read_bytes())
    os.chmod(ro, stat.S_IREAD)
    try:
        with pytest.raises(tw.TagWriteError, match="read-only"):
            tw.write_tags(ro, {"title": "x"})
    finally:
        os.chmod(ro, stat.S_IWRITE | stat.S_IREAD)
    with pytest.raises(tw.TagWriteError, match="not found"):
        tw.write_tags(tmp_path / "nope.mp3", {"title": "x"})
    bad = tmp_path / "bad.flac"
    bad.write_bytes(b"not audio at all")
    with pytest.raises(tw.TagWriteError):
        tw.write_tags(bad, {"title": "x"})
    assert bad.read_bytes() == b"not audio at all" and not list(tmp_path.glob(".*moum-tmp*"))
    with pytest.raises(tw.TagWriteError, match="not supported"):
        tw.write_tags(tmp_path / "x.xyz", {"title": "x"})


def test_locked_file_is_reported(tmp_path):
    p = make_file(tmp_path, ".wav")
    with open(p, "rb"):                                  # Windows: an open handle blocks the replace
        try:
            tw.write_tags(p, {"title": "x"})
        except tw.TagWriteError as exc:
            assert "locked" in str(exc) or "permission" in str(exc)
    assert not list(tmp_path.glob(".*moum-tmp*"))


def test_write_files_keeps_going_and_logs_old_values(tmp_path):
    a, b = make_file(tmp_path, ".flac"), tmp_path / "bad.mp3"
    b.write_bytes(b"junk")
    tw.write_tags(a, {"title": "Old"})
    log = tmp_path / "player_tag_log.jsonl"
    seen = []
    res = tw.write_files([(b, {"title": "x"}, None), (a, {"title": "New"}, None), (a, {"title": "New"}, None)],
                         log, progress=lambda i, n: seen.append((i, n)))
    assert [Path(x).name for x in res.written] == ["song.flac"] and len(res.unchanged) == 1
    assert [Path(p).name for p, _w in res.failed] == ["bad.mp3"] and seen[-1] == (3, 3)
    lines = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 1 and lines[0]["old"]["title"] == "Old" and lines[0]["path"].endswith("song.flac")
    res = tw.write_files([(a, {"title": "Newer"}, None)] * 3, log, cancel=lambda: True)
    assert res.cancelled and not res.written


def test_diff_for_track_follows_the_library_values(tmp_path):
    from moum_player.library.models import Track

    p = make_file(tmp_path, ".mp3")
    tw.write_tags(p, {"title": "Same", "artist": "A", "year": 2000, "bpm": 120})
    cov = tmp_path / "c.png"
    cov.write_bytes(PNG)
    t = Track(id=1, path=str(p), title="Same", artist="B", album="Alb", year=2000, bpm=120.2, track_number=1,
              album_artist="Various Artists", art_file=str(cov))
    d = tw.diff_for_track(t)
    assert set(d) == {"artist", "album", "track_no", "album_artist", "compilation", "cover"}
    assert d["artist"] == ("A", "B")
    tw.write_tags(p, tw.values_from_track(t), cover=tw.cover_bytes(t))
    assert tw.diff_for_track(t) == {}


def test_id3v24_frames_and_other_pictures_survive(tmp_path):
    from mutagen.id3 import APIC, ID3, RVA2, TDRL, TXXX

    p = make_file(tmp_path, ".mp3")
    a = mutagen.File(str(p))
    a.add_tags()
    a.tags.add(RVA2(desc="track", channel=1, gain=-3.5, peak=0.9))
    a.tags.add(TDRL(encoding=3, text=["2019-05-12"]))
    a.tags.add(APIC(encoding=3, mime="image/png", type=4, desc="", data=PNG + b"x"))
    a.tags.add(TXXX(encoding=3, desc="LABEL", text=["Old Label"]))
    a.save()
    tw.write_tags(p, {"title": "T", "label": "New"}, cover=PNG)
    t = ID3(str(p))
    assert t.getall("RVA2") and t.getall("TDRL")
    assert sorted(x.type for x in t.getall("APIC")) == [3, 4]          # the back cover is still there
    assert not t.getall("TXXX:LABEL") and str(t["TPUB"]) == "New"
    assert tw.read_values(p)["label"] == "New"
    # the front cover can be taken out again, the other picture stays
    assert tw.write_tags(p, {}, drop_cover=True) is True
    assert [x.type for x in ID3(str(p)).getall("APIC")] == [4]


@pytest.mark.parametrize("ext", [".flac", ".ogg", ".m4a"])
def test_drop_front_cover(tmp_path, ext):
    p = make_file(tmp_path, ext)
    tw.write_tags(p, {"title": "T"}, cover=PNG)
    assert tw.read_values(p)["cover_sha"]
    assert tw.write_tags(p, {}, drop_cover=True) is True
    assert tw.read_values(p)["cover_sha"] == "" and tw.read_values(p)["title"] == "T"


# ---- year only / full date -----------------------------------------------------------------------------------------
def _set_date(p: Path, ext: str, date: str) -> None:
    if ext in (".mp3", ".wav", ".aiff"):
        from mutagen.id3 import TDRC
        a = mutagen.File(str(p)) if ext == ".mp3" else (
            __import__("mutagen.wave", fromlist=["WAVE"]).WAVE(str(p)) if ext == ".wav"
            else __import__("mutagen.aiff", fromlist=["AIFF"]).AIFF(str(p)))
        if a.tags is None:
            a.add_tags()
        a.tags.add(TDRC(encoding=3, text=[date]))
        a.save()
    elif ext == ".m4a":
        a = mutagen.File(str(p))
        a.add_tags() if a.tags is None else None
        a.tags["\xa9day"] = [date]
        a.save()
    else:
        a = mutagen.File(str(p))
        a.add_tags() if a.tags is None else None
        a.tags["date"] = [date]
        a.save()


def _date_of(p: Path, ext: str) -> str:
    a = mutagen.File(str(p)) if ext not in (".wav", ".aiff") else None
    if ext == ".wav":
        from mutagen.wave import WAVE
        a = WAVE(str(p))
    elif ext == ".aiff":
        from mutagen.aiff import AIFF
        a = AIFF(str(p))
    return tw._raw_date(a, ext)


@pytest.mark.parametrize("ext", [".mp3", ".m4a", ".flac", ".ogg", ".wav", ".aiff"])
def test_year_only_keeps_a_full_date(tmp_path, ext):
    p = make_file(tmp_path, ext)
    _set_date(p, ext, "2019-05-12")
    assert tw.read_values(p)["year"] == 2019
    assert tw.write_tags(p, {"year": 2019, "title": "T"}) is True           # year unchanged: date untouched
    assert _date_of(p, ext) == "2019-05-12"
    assert tw.write_tags(p, {"year": 2020}) is True                          # changed: only the year part moves
    assert _date_of(p, ext) == "2020-05-12" and tw.read_values(p)["year"] == 2020
    assert tw.write_tags(p, {"year": 2020}) is False
    tw.write_tags(p, {"year": 0})
    assert tw.read_values(p)["year"] == 0
    tw.write_tags(p, {"year": 2001})                                          # a bare year stays a bare year
    assert _date_of(p, ext) == "2001"


# ---- undo ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("ext", [".mp3", ".m4a", ".flac", ".ogg", ".wav", ".aiff"])
def test_undo_restores_tags_date_and_cover(tmp_path, ext):
    p = make_file(tmp_path, ext)
    OLD_COVER = PNG + b"\x00"
    tw.write_tags(p, {"title": "Old", "artist": "A", "year": 2019, "track_no": 2}, cover=OLD_COVER)
    _set_date(p, ext, "2019-05-12")
    log = tmp_path / tw.LOG_NAME
    res = tw.write_files([(p, {"title": "New", "year": 2020, "track_no": 5}, PNG)], log)
    assert res.written and tw.read_values(p)["cover_sha"] == hashlib.sha1(PNG).hexdigest()
    (b,) = tw.list_batches(log)
    assert b.files == 1
    plan = tw.plan_restore(log, b)
    assert plan[0].status == "ok" and "title" in plan[0].diff and "cover" in plan[0].diff
    r = tw.restore_batch(log, b)
    assert r.restored == [str(p)] and not r.skipped and not r.failed
    got = tw.read_values(p)
    assert got["title"] == "Old" and got["year"] == 2019 and got["track_no"] == 2 and got["artist"] == "A"
    assert got["cover_sha"] == hashlib.sha1(OLD_COVER).hexdigest()
    assert _date_of(p, ext) == "2019-05-12"
    assert tw.list_batches(log) == []                                        # done: not listed again


def test_undo_skips_changed_and_missing_files_and_drops_a_new_cover(tmp_path):
    a = tmp_path / "a"
    a.mkdir()
    pa, pb = make_file(a, ".flac"), make_file(tmp_path, ".mp3")
    pc = tmp_path / "c.mp3"
    pc.write_bytes(pb.read_bytes())
    for p in (pa, pb, pc):
        tw.write_tags(p, {"title": "Old"})
    log = tmp_path / tw.LOG_NAME
    tw.write_files([(p, {"title": "New"}, PNG if p == pa else None) for p in (pa, pb, pc)], log)
    tw.write_tags(pb, {"title": "Someone else"})                             # changed after our write
    pc.unlink()                                                              # gone
    (b,) = tw.list_batches(log)
    r = tw.restore_batch(log, b)
    assert r.restored == [str(pa)] and sorted(Path(x).name for x, _w in r.skipped) == ["c.mp3", "song.mp3"]
    assert tw.read_values(pa)["title"] == "Old" and tw.read_values(pa)["cover_sha"] == ""   # there was no cover before
    assert tw.read_values(pb)["title"] == "Someone else"


def test_undo_when_the_old_cover_was_pruned_keeps_the_cover_and_says_so(tmp_path):
    p = make_file(tmp_path, ".mp3")
    tw.write_tags(p, {"title": "Old"}, cover=PNG + b"\x01")
    log = tmp_path / tw.LOG_NAME
    tw.write_files([(p, {"title": "New"}, PNG)], log)
    for f in (tmp_path / tw.COVERS_NAME).glob("*.img"):
        f.unlink()
    (b,) = tw.list_batches(log)
    assert tw.plan_restore(log, b)[0].cover_note
    r = tw.restore_batch(log, b)
    assert r.restored and r.notes and tw.read_values(p)["title"] == "Old"
    assert tw.read_values(p)["cover_sha"] == hashlib.sha1(PNG).hexdigest()


def test_log_rotation_and_cover_cap(tmp_path, monkeypatch):
    log = tmp_path / tw.LOG_NAME
    monkeypatch.setattr(tw, "LOG_MAX_BYTES", 2000)
    old = {"time": "2000-01-01T00:00:00", "batch": "x", "path": "p", "old": {}, "new": {}, "old_cover": "gone.img"}
    log.write_text("".join(json.dumps(old) + "\n" for _ in range(50)), encoding="utf-8")
    (tmp_path / tw.COVERS_NAME).mkdir()
    (tmp_path / tw.COVERS_NAME / "gone.img").write_bytes(b"x")
    p = make_file(tmp_path, ".mp3")
    tw.write_files([(p, {"title": "T"}, None)], log)
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["path"].endswith("song.mp3")   # old ones aged out
    assert not (tmp_path / tw.COVERS_NAME / "gone.img").exists()
    monkeypatch.setattr(tw, "COVERS_MAX_FILES", 2)
    d = tmp_path / tw.COVERS_NAME
    for i in range(4):
        (d / f"{i}.img").write_bytes(b"x")
        os.utime(d / f"{i}.img", (1000 + i, 1000 + i))
    tw._prune_covers(log)
    assert sorted(f.name for f in d.glob("*.img")) == ["2.img", "3.img"]

def test_player_lets_go_of_the_file_only_around_the_replace(tmp_path, monkeypatch):
    """Review B2: the player's hold / release (engine.hold_file) wraps the moment the file is replaced,
    also when the replace fails, and a failing guard never stops the write."""
    p = make_file(tmp_path, ".flac")
    calls = []
    real_replace = os.replace

    def replace(a, b):
        calls.append("replace")
        return real_replace(a, b)

    monkeypatch.setattr(tw.os, "replace", replace)
    tw.set_file_guard(lambda x: calls.append(("hold", Path(x).name)), lambda x: calls.append(("release", Path(x).name)))
    try:
        assert tw.write_tags(p, {"title": "A"})
        assert calls == [("hold", "song.flac"), "replace", ("release", "song.flac")]
        calls.clear()
        assert not tw.write_tags(p, {"title": "A"})          # nothing to change: the player is not disturbed
        assert calls == []

        def locked(a, b):
            raise PermissionError("in use")

        monkeypatch.setattr(tw.os, "replace", locked)
        with pytest.raises(tw.TagWriteError):
            tw.write_tags(p, {"title": "B"})
        assert calls == [("hold", "song.flac"), ("release", "song.flac")]

        monkeypatch.setattr(tw.os, "replace", real_replace)
        tw.set_file_guard(lambda x: 1 / 0, lambda x: 1 / 0)
        assert tw.write_tags(p, {"title": "C"}) and tw.read_values(p)["title"] == "C"
    finally:
        tw.set_file_guard()
