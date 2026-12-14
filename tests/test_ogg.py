"""OGG (Ogg Vorbis and Opus): played with libsndfile, imported when Settings › Library › File types has OGG on,
and left out of the exports whose player cannot read them (moum deck, rekordbox; Traktor reads Vorbis, not Opus)."""
import numpy as np
import pytest
import soundfile as sf

from moum_player.audio import sources
from moum_player.library import convert, importer
from moum_player.library.models import Track
from moum_player.library.tags import read_file_tags
from moum_player.settings import DEFAULTS

needs_ogg = pytest.mark.skipif("OGG" not in sf.available_formats(), reason="this libsndfile has no Ogg")


def _write(path, subtype="VORBIS", rate=44100, secs=3.0, title="Song"):
    import mutagen

    t = np.arange(int(rate * secs)) / rate
    x = np.stack([np.sin(2 * np.pi * 440 * t), np.sin(2 * np.pi * 660 * t)], 1).astype("float32") * 0.3
    sf.write(str(path), x, rate, format="OGG", subtype=subtype)
    m = mutagen.File(str(path))
    m["title"], m["artist"], m["album"] = title, "Artist", "Album"
    m.save()
    return path


@needs_ogg
@pytest.mark.parametrize("name,subtype,rate", [("a.ogg", "VORBIS", 44100), ("b.opus", "OPUS", 48000),
                                               ("c.oga", "VORBIS", 44100)])
def test_ogg_and_opus_play_and_seek(tmp_path, name, subtype, rate):
    p = _write(tmp_path / name, subtype, rate)
    assert sources.can_play(str(p))
    src = sources.open_source(str(p), 48000, 3.0)
    try:
        assert isinstance(src, sources.SoundFileSource)
        assert src.samplerate == rate and src.channels == 2 and src.frames == int(rate * 3.0)
        assert src.read(1000).shape == (1000, 2)
        src.seek(rate * 2)                                   # seeking works in Ogg too
        tail = src.read(rate * 5)
        assert rate - 2000 <= len(tail) <= rate and float(np.abs(tail).max()) > 0.2
    finally:
        src.close()
    t = read_file_tags(p)
    assert (t.title, t.artist, t.album) == ("Song", "Artist", "Album") and t.duration == pytest.approx(3.0, abs=0.5)


def test_a_broken_ogg_file_is_an_error_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "find_ffmpeg", lambda: None)
    (tmp_path / "x.ogg").write_bytes(b"OggS" + b"\0" * 40)
    with pytest.raises(sources.SourceError):
        sources.open_source(str(tmp_path / "x.ogg"), 44100)


def test_an_ogg_file_libsndfile_cannot_open_falls_back_to_ffmpeg(tmp_path, monkeypatch):
    (tmp_path / "x.ogg").write_bytes(b"OggS" + b"\0" * 40)
    monkeypatch.setattr(sources, "find_ffmpeg", lambda: "ffmpeg")
    made = []
    monkeypatch.setattr(sources, "FfmpegSource", lambda path, rate, dur: made.append(path) or "ff")
    assert sources.open_source(str(tmp_path / "x.ogg"), 44100) == "ff" and made == [str(tmp_path / "x.ogg")]


@needs_ogg
def test_add_folder_imports_ogg_when_the_type_is_on(tmp_path):
    _write(tmp_path / "one.ogg", title="One")
    _write(tmp_path / "two.opus", "OPUS", 48000, title="Two")
    assert "ogg" in importer.DEFAULT_TYPES and "ogg" in DEFAULTS["import_types"]
    r = importer.scan([str(tmp_path)], types=importer.DEFAULT_TYPES)
    assert sorted(i.tags.title for i in r.items) == ["One", "Two"] and not r.skipped_types
    off = importer.scan([str(tmp_path)], types=("flac", "mp3"))
    assert not off.items and off.skipped_types == {".ogg": 1, ".opus": 1}   # the summary says they were left


def test_ogg_can_be_converted(tmp_path):
    (tmp_path / "x.ogg").write_bytes(b"x")
    items = convert.plan([Track(id=1, path=str(tmp_path / "x.ogg"), file_format="ogg")], "aiff", ffmpeg=False)
    assert items[0].skip == ""


def _export_panel(qtbot, fmt, preset="dj"):
    from moum_player.ui.export_panel import ExportContext, ExportPanel

    tracks = [Track(id=1, path="/m/a.flac", duration=60), Track(id=2, path="/m/b.ogg", duration=60),
              Track(id=3, path="/m/c.OPUS", duration=60), Track(id=4, path="/m/d.mp3", duration=60)]
    drives = [{"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": ""}]
    p = ExportPanel(drives, len(tracks), 240.0, [], ctx=ExportContext(tracks=tracks))
    qtbot.addWidget(p)
    p.state.update(format=fmt, preset=preset)
    p.rebuild()
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)   # the labels of the first build go
    return p


@pytest.mark.parametrize("fmt,preset,kept,note", [
    ("deck", "dj", ["a.flac", "d.mp3"], "2 OGG songs are left out: moum deck cannot play them."),
    ("deck_pc", "dj", ["a.flac", "d.mp3"], "2 OGG songs are left out: moum deck cannot play them."),
    ("rekordbox", "dj", ["a.flac", "d.mp3"], "2 OGG songs are left out: rekordbox cannot play them."),
    ("traktor", "dj", ["a.flac", "b.ogg", "d.mp3"], "1 Opus song is left out: Traktor cannot play them."),
    ("deck", "backup", ["a.flac", "b.ogg", "c.OPUS", "d.mp3"], ""),      # moum player on the other PC plays them
])
def test_exports_leave_out_what_their_player_cannot_play(qtbot, fmt, preset, kept, note):
    from PySide6.QtWidgets import QLabel

    p = _export_panel(qtbot, fmt, preset)
    assert [t.path.rsplit("/", 1)[1] for t in p.chosen_tracks()] == kept
    assert p.song_count() == len(kept)
    texts = [w.text() for w in p.findChildren(QLabel)]
    if note:
        assert note in texts
    else:
        assert not any("left out" in t for t in texts)



def test_opus_is_told_by_its_content_whatever_its_name(tmp_path, qtbot):
    """Some tools save Opus as .ogg: Traktor's export leaves it out all the same; real Vorbis stays in."""
    from moum_player.ui.export_panel import ExportContext, ExportPanel

    sources.is_opus.cache_clear()
    vorbis = _write(tmp_path / "vorbis.ogg")
    opus_as_ogg = _write(tmp_path / "opus.ogg", "OPUS", 48000)
    opus_as_oga = _write(tmp_path / "opus.oga", "OPUS", 48000)
    assert [sources.is_opus(str(p)) for p in (vorbis, opus_as_ogg, opus_as_oga)] == [False, True, True]
    assert sources.is_opus(str(tmp_path / "gone.ogg")) is False and sources.is_opus("x.opus")
    tracks = [Track(id=i, path=str(p), duration=60) for i, p in enumerate((vorbis, opus_as_ogg, opus_as_oga), 1)]
    drives = [{"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": ""}]
    p = ExportPanel(drives, len(tracks), 180.0, [], ctx=ExportContext(tracks=tracks))
    qtbot.addWidget(p)
    p.state.update(format="traktor", preset="dj")
    p.rebuild()
    assert [t.path for t in p.chosen_tracks()] == [str(vorbis)]
    assert len(p.left_out()) == 2


def test_an_old_settings_file_keeps_ogg_off(tmp_path):
    """OGG is on for new users only: the file types someone chose before are kept, also after a save."""
    import json

    from moum_player.settings import Settings

    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"import_types": ["flac", "mp3", "m4a", "wav", "aiff"]}), encoding="utf-8")
    s = Settings(f)
    assert "ogg" not in s.get("import_types")
    s.set("volume", 0.5)
    assert "ogg" not in Settings(f).get("import_types")
    assert "ogg" in Settings(tmp_path / "new.json").get("import_types")


def test_a_folder_of_only_ogg_songs_is_not_added_to_moum_deck(tmp_path):
    """Review O4: moum deck cannot play OGG, so an import adds to moum deck only the folders that hold a song it
    can play; the folders still go to Settings › Library."""
    only_ogg, mixed = tmp_path / "only_ogg", tmp_path / "mixed"
    only_ogg.mkdir()
    mixed.mkdir()
    _write(only_ogg / "one.ogg", title="One")
    _write(only_ogg / "two.opus", "OPUS", 48000, title="Two")
    _write(mixed / "three.ogg", title="Three")
    sf.write(str(mixed / "four.wav"), np.zeros((4410, 2), dtype="float32"), 44100)
    r = importer.scan([str(only_ogg), str(mixed)], types=importer.DEFAULT_TYPES)
    res = importer.run(r, "link")
    assert len(res.added) == 4 and sorted(res.folders) == sorted([str(only_ogg), str(mixed)])
    assert res.deck_folders == [str(mixed)]
    ogg_only = importer.run(importer.scan([str(only_ogg)], types=importer.DEFAULT_TYPES), "link")
    assert ogg_only.folders == [str(only_ogg)] and ogg_only.deck_folders == []
