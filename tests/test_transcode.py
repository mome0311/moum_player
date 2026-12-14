"""library/transcode.py: every format available here, cancel, atomic temp cleanup, tags + cover."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from synth import write_audio

from moum_player.library import tag_writer as tw
from moum_player.library import transcode as T

# any bytes will do: mutagen stores them, the sha is compared
COVER = b"\xff\xd8\xff\xe0" + b"cover-bytes" * 40 + b"\xff\xd9"
TAGS = {"title": "Song", "artist": "Art", "album": "Alb", "album_artist": "AA", "genre": "House", "year": 2020,
        "track_no": 3, "track_total": 9, "disc_no": 1, "disc_total": 2, "label": "Lbl", "catalog_no": "CAT-1"}
NATIVE = [k for k in T.available_formats() if k in ("aiff", "wav", "flac", "mp3")]


def _frames(n=22050, ch=2):
    t = np.arange(n)
    return np.tile((0.3 * np.sin(2 * np.pi * 440 * t / 44100)).astype(np.float32)[:, None], (1, ch))


def _leftovers(folder):
    return [p.name for p in Path(folder).iterdir() if p.name.startswith(".")]


def test_formats_table():
    assert set(T.FORMATS) == {"aiff", "wav", "flac", "alac", "mp3", "aac"}
    assert T.FORMATS["aiff"].ext == ".aiff" and T.FORMATS["alac"].ext == ".m4a" and T.FORMATS["aac"].ext == ".m4a"
    assert T.FORMATS["flac"].lossless and not T.FORMATS["mp3"].lossless
    assert T.FORMATS["alac"].needs_ffmpeg and T.FORMATS["aac"].needs_ffmpeg
    assert 24 in T.FORMATS["aiff"].bit_depths and 320 in T.FORMATS["mp3"].bitrates
    assert {"aiff", "wav", "flac"} <= set(T.available_formats())


def test_unavailable_without_ffmpeg(monkeypatch):
    monkeypatch.setattr(T, "find_ffmpeg", lambda: None)
    av = T.available_formats()
    assert "alac" not in av and "aac" not in av and "aiff" in av
    with pytest.raises(T.TranscodeError, match="ffmpeg"):
        T.encode_pcm(_frames(100), 44100, Path("x.m4a"), "alac")


@pytest.mark.parametrize("fmt", NATIVE)
def test_encode_pcm_float_and_int16(tmp_path, fmt):
    for i, data in enumerate((_frames(), (_frames() * 32767).astype(np.int16))):
        dst = tmp_path / f"a{i}{T.FORMATS[fmt].ext}"
        out = T.encode_pcm(data, 44100, dst, fmt, tags=TAGS, cover=COVER)
        assert out == dst and dst.exists()
        info = sf.info(str(dst))
        assert info.samplerate == 44100 and info.channels == 2 and abs(info.frames - 22050) < 2200
        t = tw.read_values(dst)
        assert (t["title"], t["artist"], t["album"], t["album_artist"], t["genre"], t["year"]) == \
               ("Song", "Art", "Alb", "AA", "House", 2020)
        assert (t["track_no"], t["track_total"], t["disc_no"], t["disc_total"]) == (3, 9, 1, 2)
        assert (t["label"], t["catalog_no"]) == ("Lbl", "CAT-1")
        assert tw.read_cover(dst) == COVER
    assert _leftovers(tmp_path) == []


@pytest.mark.parametrize("fmt", [k for k in NATIVE if k != "mp3"])
def test_bit_depth(tmp_path, fmt):
    for d in (16, 24):
        p = T.encode_pcm(_frames(2000), 44100, tmp_path / f"d{d}{T.FORMATS[fmt].ext}", fmt, {"bit_depth": d})
        assert sf.info(str(p)).subtype == f"PCM_{d}"


def test_mp3_bitrate_orders_size(tmp_path):
    if "mp3" not in NATIVE:
        pytest.skip("no mp3 encoder")
    noise = (np.random.default_rng(1).standard_normal((44100 * 3, 2)) * 0.1).astype(np.float32)
    size = {b: T.encode_pcm(noise, 44100, tmp_path / f"m{b}.mp3", "mp3", {"bitrate": b}).stat().st_size
            for b in (128, 320, T.BITRATE_V0)}
    assert size[128] < size[T.BITRATE_V0] < size[320]


def test_encode_file_roundtrip_tags_and_cover(tmp_path):
    src = write_audio(tmp_path / "s.wav", 30000, kind="sine", subtype="PCM_24")
    tw.write_tags(src, TAGS, cover=COVER)
    for fmt in NATIVE:
        if fmt == "wav":
            continue
        dst = tmp_path / f"o{T.FORMATS[fmt].ext}"
        seen = []
        T.encode_file(src, dst, fmt, progress=seen.append)
        assert seen and seen[-1] == 1.0
        t = tw.read_values(dst)
        assert t["title"] == "Song" and t["label"] == "Lbl" and t["track_total"] == 9
        assert tw.read_cover(dst) == COVER
        if fmt != "mp3":
            assert sf.info(str(dst)).subtype == "PCM_24"            # default: the source's depth
            a, ra = sf.read(str(src))
            b, rb = sf.read(str(dst))
            assert np.allclose(a, b, atol=2e-6) and ra == rb
    assert _leftovers(tmp_path) == []


def test_encode_file_no_tags(tmp_path):
    src = write_audio(tmp_path / "s.wav", 3000)
    tw.write_tags(src, TAGS, cover=COVER)
    T.encode_file(src, tmp_path / "o.flac", "flac", copy_tags=False)
    assert tw.read_values(tmp_path / "o.flac")["title"] == "" and tw.read_cover(tmp_path / "o.flac") is None


def test_cancel_leaves_nothing(tmp_path):
    src = write_audio(tmp_path / "s.wav", 200000)
    dst = tmp_path / "o.aiff"
    with pytest.raises(T.TranscodeCancelled):
        T.encode_file(src, dst, "aiff", cancel=lambda: True)
    assert not dst.exists() and _leftovers(tmp_path) == []
    calls = {"n": 0}

    def late():
        calls["n"] += 1
        return calls["n"] > 2
    with pytest.raises(T.TranscodeError):
        T.encode_file(src, dst, "aiff", cancel=late)
    assert not dst.exists() and _leftovers(tmp_path) == []
    with pytest.raises(T.TranscodeCancelled):
        T.encode_pcm(_frames(300000), 44100, tmp_path / "p.flac", "flac", cancel=lambda: True)
    assert not (tmp_path / "p.flac").exists() and _leftovers(tmp_path) == []


def test_failure_keeps_existing_destination_and_cleans_temp(tmp_path, monkeypatch):
    src = write_audio(tmp_path / "s.wav", 3000)
    dst = tmp_path / "o.aiff"
    dst.write_bytes(b"old")

    def boom(*a, **k):
        raise tw.TagWriteError("nope")
    monkeypatch.setattr(tw, "write_tags", boom)
    monkeypatch.setattr(T, "read_source_tags", lambda s: ({"title": "x"}, None))
    with pytest.raises(T.TranscodeError, match="tags"):
        T.encode_file(src, dst, "aiff")
    assert dst.read_bytes() == b"old" and _leftovers(tmp_path) == []


def test_errors_are_user_facing(tmp_path):
    with pytest.raises(T.TranscodeError, match="not found"):
        T.encode_file(tmp_path / "missing.wav", tmp_path / "o.aiff", "aiff")
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not audio")
    with pytest.raises(T.TranscodeError):
        T.encode_file(bad, tmp_path / "o.aiff", "aiff")
    with pytest.raises(T.TranscodeError, match="Unknown"):
        T.encode_file(bad, tmp_path / "o.xyz", "xyz")
    src = write_audio(tmp_path / "s.wav", 100)
    with pytest.raises(T.TranscodeError, match="same"):
        T.encode_file(src, src, "wav")
    assert _leftovers(tmp_path) == []


def test_ffmpeg_command_lines():
    f = T.FORMATS
    assert T._ffmpeg_out_args(f["aiff"], {"bit_depth": 24}, 44100, 16)[:2] == ["-c:a", "pcm_s24be"]
    assert "s32p" in T._ffmpeg_out_args(f["alac"], {"bit_depth": 24}, 44100, 16)
    aac = T._ffmpeg_out_args(f["aac"], {"bitrate": 192}, 44100, 16)
    assert "192k" in aac and "aac" in aac
    assert "-q:a" in T._ffmpeg_out_args(f["mp3"], {"bitrate": T.BITRATE_V0}, 44100, 16)
    assert "44100" in T._ffmpeg_out_args(f["mp3"], {"bitrate": 320}, 96000, 16)


def test_ffmpeg_route_with_a_fake_ffmpeg(tmp_path, monkeypatch):
    """No real ffmpeg needed: a stand-in program that just writes the output file."""
    fake = tmp_path / "fake_ffmpeg.py"
    fake.write_text("import sys\nout = sys.argv[-1]\nassert out.startswith('file:')\n"
                    "open(out[5:],'wb').write(b'M4A')\n", encoding="utf-8")
    monkeypatch.setattr(T, "find_ffmpeg", lambda: "fake")
    real = T.subprocess.Popen
    monkeypatch.setattr(T.subprocess, "Popen", lambda cmd, **kw: real([sys.executable, str(fake), *cmd[1:]], **kw))
    src = write_audio(tmp_path / "s.wav", 3000)
    monkeypatch.setattr(T, "read_source_tags", lambda s: ({}, None))
    out = T.encode_file(src, tmp_path / "o.m4a", "aac", {"bitrate": 128})
    assert out.read_bytes() == b"M4A" and _leftovers(tmp_path) == []
    out2 = T.encode_pcm(_frames(1000), 44100, tmp_path / "p.m4a", "alac")
    assert out2.exists() and _leftovers(tmp_path) == []


def test_ffmpeg_gets_files_with_the_file_protocol(tmp_path, monkeypatch):
    """A name like "concat:..." or "subfile,..." is never read by ffmpeg as another protocol: every path goes in as
    file:<path> (review note on OGG). With a real ffmpeg: a file whose name has ":" and "," converts and plays."""
    from moum_player.audio import sources as S
    assert S.ffmpeg_path_arg("C:\\Music\\a.ogg") == "file:C:\\Music\\a.ogg"
    assert S.ffmpeg_path_arg(tmp_path / "a.ogg") == "file:" + str(tmp_path / "a.ogg")
    if S.find_ffmpeg() is None:
        pytest.skip("no ffmpeg")
    monkeypatch.setattr(T, "read_source_tags", lambda s: ({}, None))
    d = tmp_path / "concat:x,subfile,y"
    d.mkdir()
    src = write_audio(d / "a:b,c.wav", 3000)
    out = T.encode_file(src, d / "a:b,c.m4a", "alac", {"bit_depth": 16})
    assert out.exists() and out.stat().st_size > 0 and _leftovers(d) == []
    s = S.FfmpegSource(str(out), 44100, 3000 / 44100)
    try:
        got = s.read(1000)
    finally:
        s.close()
    assert len(got) > 0
