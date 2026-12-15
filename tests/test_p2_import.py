"""P2 import core (library/importer.py, tags.py, mojibake.py, itunes_xml.py, player_db v2) - Qt-free.
Everything lives under tmp_path: synthetic tagged audio files, a synthetic iTunes XML."""
import os
import threading
from pathlib import Path

import pytest

from moum_player import paths
from moum_player.library import importer, mojibake
from moum_player.library.importer import (IDENTICAL, IN_LIBRARY, SAME_SONG, LibraryIndex, relative_target,
                                          safe_component, unique_target)
from moum_player.library.itunes_xml import ITunesLibraryError, file_url_to_path, is_itunes_xml, parse_itunes_library
from moum_player.library.player_db import LibRow, PlayerDB, path_key
from moum_player.library.tags import read_file_tags
from p2_helpers import make_itunes_xml, make_song, sha, sjis_as_latin1
from platform_marks import windows_only
from moum_player.library.player_db import SCHEMA_VERSION as P_VERSION  # the newest (11 since U-9)


@pytest.fixture
def src(tmp_path):
    """A small "downloads" folder: an album of 3 FLAC, a WAV single, an AIFF, an OGG and a text file."""
    root = tmp_path / "incoming"
    for i in range(1, 4):
        make_song(root / "Album A" / f"t{i}.flac", f"Song {i}", "Alpha", "Album A", track=i, year=2021,
                  value=0.1 + i / 100)
    make_song(root / "single.wav", "Lone", "Beta", "", value=0.3)
    make_song(root / "deep" / "x" / "aif song.aiff", "Aiff Song", "Gamma", "G", track=7, value=0.4)
    (root / "deep" / "notes.txt").write_text("hello")
    (root / "deep" / "voice.wma").write_bytes(b"OggS" + b"\0" * 40)
    (root / "._t1.flac").write_bytes(b"\0" * 10)                  # macOS sidecar: never imported
    return root


def scan(inputs, **kw):
    return importer.scan([str(p) for p in inputs], **kw)


# ---- tags ---------------------------------------------------------------------------------------------------------
def test_read_file_tags_for_flac_wav_aiff(src):
    t = read_file_tags(src / "Album A" / "t2.flac")
    assert (t.title, t.artist, t.album, t.track_number, t.year, t.file_format) == ("Song 2", "Alpha", "Album A", 2,
                                                                                    2021, "flac")
    assert 0.9 < t.duration < 1.1 and t.size > 0 and not t.error
    w = read_file_tags(src / "single.wav")
    assert (w.title, w.artist) == ("Lone", "Beta") and 0.9 < w.duration < 1.1
    a = read_file_tags(src / "deep" / "x" / "aif song.aiff")
    assert (a.title, a.track_number) == ("Aiff Song", 7)
    bad = read_file_tags(src / "deep" / "notes.txt")
    assert bad.error


# ---- finding files, File types, ffmpeg ----------------------------------------------------------------------------------
def test_scan_finds_supported_files_and_counts_the_rest(src):
    r = scan([src])
    names = sorted(Path(it.path).name for it in r.items)
    assert names == ["aif song.aiff", "single.wav", "t1.flac", "t2.flac", "t3.flac"]
    assert r.skipped_types == {".wma": 1} and r.folder_inputs == [str(src)]
    off = scan([src], types=("flac",))
    assert len(off.items) == 3 and off.skipped_types[".wav"] == 1 and off.skipped_types[".aiff"] == 1


def test_m4a_only_with_ffmpeg(tmp_path):
    (tmp_path / "a.m4a").write_bytes(b"\0\0\0\x18ftypM4A " + b"\0" * 100)
    r = scan([tmp_path], ffmpeg=False)
    assert r.needs_ffmpeg == 1 and not r.items
    r2 = scan([tmp_path], ffmpeg=True)
    assert r2.needs_ffmpeg == 0
    assert len(r2.items) + len(r2.unreadable) == 1          # taken (a fake file: unreadable, but not skipped)


# ---- duplicates ------------------------------------------------------------------------------------------------------
def test_duplicates_same_path_identical_bytes_same_song_and_within_batch(src, tmp_path):
    lib_copy = tmp_path / "library" / "t1.flac"
    lib_copy.parent.mkdir()
    lib_copy.write_bytes((src / "Album A" / "t1.flac").read_bytes())                  # the same bytes elsewhere
    other = make_song(tmp_path / "library" / "t2.wav", "Song 2", "Alpha", "Album A", value=0.9)   # another rip
    index = LibraryIndex([
        (str(src / "single.wav"), "Lone", "Beta", "", 1.0),                            # the very same file
        (str(lib_copy), "Song 1", "Alpha", "Album A", 1.0),
        (str(other), "Song 2", "Alpha", "Album A", 1.0),
    ])
    twin = tmp_path / "incoming2" / "copy of t3.flac"
    twin.parent.mkdir()
    twin.write_bytes((src / "Album A" / "t3.flac").read_bytes())
    r = scan([src, twin.parent], index=index)
    by = {Path(it.path).name: it for it in r.items}
    assert by["single.wav"].dup == IN_LIBRARY
    assert by["t1.flac"].dup == IDENTICAL and by["t1.flac"].dup_of == str(lib_copy)
    assert by["t2.flac"].dup == SAME_SONG and by["t2.flac"].dup_of == str(other)
    assert by["t3.flac"].dup == "" and by["copy of t3.flac"].dup == IDENTICAL       # in this batch
    assert by["aif song.aiff"].dup == ""
    # Skip (default) imports only the new ones; Import takes the duplicates too, except the same file in place
    assert {Path(i.path).name for i in importer.chosen(r)} == {"t3.flac", "aif song.aiff"}
    assert {Path(i.path).name for i in importer.chosen(r, "import", "link")} == {
        "t1.flac", "t2.flac", "t3.flac", "copy of t3.flac", "aif song.aiff"}
    assert len(importer.chosen(r, "import", "copy")) == 6


def test_same_file_given_twice_is_one_item(src):
    r = scan([src, src / "single.wav", str(src / "single.wav").upper()])
    assert sum(1 for it in r.items if Path(it.path).name.lower() == "single.wav") == 1


# ---- garbled tags ------------------------------------------------------------------------------------------------------
def test_mojibake_suggestions():
    assert mojibake.suggest(sjis_as_latin1("テスト")) == "テスト"
    assert mojibake.suggest("日本語のタイトル".encode("cp932").decode("cp1252", "replace")) == "日本語のタイトル"
    assert mojibake.suggest("BeyoncÃ©") == "Beyoncé"                                 # UTF-8 read as Latin-1
    for fine in ("Café", "Motörhead", "Sigur Rós", "ÆØÅ æøå", "Björk – Homogenic", "日本語", "Hello", "", "Ölmüs Ärger"):
        assert mojibake.suggest(fine) is None, fine
    assert mojibake.check({"title": sjis_as_latin1("夜に駆ける"), "artist": "YOASOBI", "year": 2020}) == {
        "title": (sjis_as_latin1("夜に駆ける"), "夜に駆ける")}


def test_garbled_id3_is_detected_at_scan_and_repaired_on_import(tmp_path):
    f = make_song(tmp_path / "in" / "a.wav", sjis_as_latin1("夜に駆ける"), sjis_as_latin1("ヨアソビ"), "Single",
                  latin1=True)
    t = read_file_tags(f)
    assert t.title == sjis_as_latin1("夜に駆ける")                    # read as the file says (Latin-1)
    r = scan([tmp_path / "in"])
    it = r.items[0]
    assert it.fixes["title"][1] == "夜に駆ける" and it.fixes["artist"][1] == "ヨアソビ" and r.garbled == [it]
    got = []
    res = importer.run(r, "link", fix_garbled=True, on_rows=lambda rows, fx: got.append((rows, fx)))
    rows, fixes = got[0]
    assert rows[0].title == sjis_as_latin1("夜に駆ける")               # the library row keeps the file's value
    assert fixes[str(f)] == {"title": "夜に駆ける", "artist": "ヨアソビ"}  # the repair goes to the overrides
    assert res.fixes and sha(f) == sha(f)
    res2 = importer.run(r, "link", fix_garbled=False, on_rows=lambda rows, fx: got.append((rows, fx)))
    assert not res2.fixes and got[-1][1] == {}


# ---- keep in place ---------------------------------------------------------------------------------------------------
def test_link_mode_registers_in_place_and_changes_nothing(src):
    before = {p: sha(p) for p in src.rglob("*") if p.is_file()}
    r = scan([src])
    stored = []
    res = importer.run(r, "link", on_rows=lambda rows, fx: stored.extend(rows))
    assert len(res.added) == 5 and [x.path for x in stored] == [x.path for x in res.added]
    assert all(Path(x.path).parent.is_relative_to(src) for x in res.added)
    assert all(x.mode == "link" and x.origin is None for x in res.added)
    assert res.folders == [str(src)]
    assert {p: sha(p) for p in src.rglob("*") if p.is_file()} == before          # nothing written next to them
    assert not list(paths.default_music_dir().parent.glob("music_library*"))     # nothing copied


def test_link_folders_for_loose_files_are_their_folders_collapsed(src):
    files = [src / "single.wav", src / "Album A" / "t1.flac", src / "Album A" / "t2.flac"]
    r = scan(files)
    res = importer.run(r, "link")
    assert res.folders == [str(src)]                     # Album A lies inside the single's folder


# ---- copy and organise ---------------------------------------------------------------------------------------------------
def test_copy_mode_layout_and_originals_untouched(src, tmp_path):
    before = {p: sha(p) for p in src.rglob("*") if p.is_file()}
    dest = paths.default_music_dir()
    r = scan([src])
    res = importer.run(r, "copy", dest)
    got = sorted(str(Path(x.path).relative_to(dest)).replace(os.sep, "/") for x in res.added)
    assert got == ["Alpha/Album A/01 Song 1.flac", "Alpha/Album A/02 Song 2.flac", "Alpha/Album A/03 Song 3.flac",
                   "Beta/Unknown Album/Lone.wav", "Gamma/G/07 Aiff Song.aiff"]
    for x in res.added:
        assert x.mode == "copy" and sha(x.path) == sha(x.origin) and Path(x.origin).is_relative_to(src)
        assert abs(os.stat(x.path).st_mtime - os.stat(x.origin).st_mtime) < 2      # copystat
    assert {p: sha(p) for p in src.rglob("*") if p.is_file()} == before
    assert res.folders == [str(dest)]
    assert not list(dest.rglob("*" + importer.PART_SUFFIX))
    # again: the identical files are already there - reused, nothing new
    res2 = importer.run(scan([src]), "copy", dest)
    assert res2.reused == 5 and sorted(x.path for x in res2.added) == sorted(x.path for x in res.added)


def test_other_layouts(src):
    it = scan([src / "Album A" / "t2.flac"]).items[0]
    assert relative_target(it, "artist_album") == os.path.join("Alpha", "Album A", "Song 2.flac")
    assert relative_target(it, "artist_dash_album") == os.path.join("Alpha - Album A", "02 Song 2.flac")
    assert relative_target(it, "nonsense") == os.path.join("Alpha", "Album A", "02 Song 2.flac")


def test_unsafe_names_are_made_safe():
    assert safe_component('AC/DC: "Back" <in> Black?*|', "x") == "AC_DC_ _Back_ _in_ Black___"
    assert safe_component("  trailing dots... ", "x") == "trailing dots"
    assert safe_component("CON", "x") == "CON_" and safe_component("nul.txt", "x") == "nul.txt_"
    assert safe_component("", "Unknown Artist") == "Unknown Artist" and safe_component("???", "F") == "F"
    assert len(safe_component("a" * 400, "x")) == importer.MAX_COMPONENT
    assert safe_component("tab\there\nnew", "x") == "tab_here_new"


def test_compilation_goes_to_various_artists_and_discs_get_a_prefix(tmp_path):
    a = make_song(tmp_path / "c" / "1.flac", "One", "A1", "Comp", track=1, value=0.11)
    b = make_song(tmp_path / "c" / "2.flac", "Two", "A2", "Comp", track=2, value=0.12)
    r = scan([tmp_path / "c"])
    groups = importer._album_groups(r.items, True)
    rels = sorted(relative_target(it, groups=groups) for it in r.items)
    assert rels == [os.path.join("Various Artists", "Comp", "01 One.flac"),
                    os.path.join("Various Artists", "Comp", "02 Two.flac")]
    assert a.exists() and b.exists()


def test_name_clash_with_a_different_file_gets_a_number(tmp_path):
    dest = tmp_path / "dest"
    taken_by_other = dest / "Alpha" / "Album A" / "01 Song 1.flac"
    taken_by_other.parent.mkdir(parents=True)
    taken_by_other.write_bytes(b"someone else's file")
    s = make_song(tmp_path / "s" / "a.flac", "Song 1", "Alpha", "Album A", track=1)
    s2 = make_song(tmp_path / "s2" / "b.flac", "Song 1", "Alpha", "Album A", track=1, value=0.5)
    res = importer.run(scan([s, s2]), "copy", dest, duplicates="import")
    names = sorted(Path(x.path).name for x in res.added)
    assert names == ["01 Song 1 (2).flac", "01 Song 1 (3).flac"]
    assert taken_by_other.read_bytes() == b"someone else's file"
    t, same = unique_target(str(taken_by_other), str(s), set())
    assert t.endswith("(2).flac") and same                                   # identical bytes there now


# ---- cancel ------------------------------------------------------------------------------------------------------------------
def test_cancel_during_scan_and_during_copy_leaves_no_partial_file(src, tmp_path, monkeypatch):
    ev = threading.Event()
    n = {"i": 0}

    def cancel_after_two():
        n["i"] += 1
        return n["i"] > 2

    r = importer.scan([str(src)], cancel=cancel_after_two)
    assert r.cancelled
    full = scan([src])
    dest = tmp_path / "dest"
    calls = {"i": 0}
    real_read = importer.COPY_CHUNK
    monkeypatch.setattr(importer, "COPY_CHUNK", 64)                          # many chunks per file

    def cancel_mid_copy():
        calls["i"] += 1
        return calls["i"] > 40

    stored = []
    res = importer.run(full, "copy", dest, cancel=cancel_mid_copy, on_rows=lambda rows, fx: stored.extend(rows))
    assert res.cancelled and len(res.added) < 5
    assert not list(dest.rglob("*" + importer.PART_SUFFIX))                 # the unfinished copy was removed
    on_disk = sorted(str(p) for p in dest.rglob("*") if p.is_file())
    assert on_disk == sorted(x.path for x in res.added) == sorted(x.path for x in stored)
    assert importer.COPY_CHUNK == 64 and real_read > 64
    ev.set()


# ---- iTunes / Music library XML -----------------------------------------------------------------------------------------------
def test_itunes_xml_parse_and_import(tmp_path):
    media = tmp_path / "iTunes Media" / "Music"
    a = make_song(media / "Artist" / "Alb" / "01 a.flac", "", "", "", value=0.2)        # untagged: XML fills in
    b = make_song(media / "Artist" / "Alb" / "02 b#1 [x].wav", "B tag", "Tagged", "Alb", value=0.3)
    xml = make_itunes_xml(tmp_path / "Library.xml", [
        {"path": a, "Name": "From XML", "Artist": "XML Artist", "Album": "Alb", "Year": 1999, "Track Number": 1,
         "Total Time": 1000},
        {"path": b, "Name": "B xml", "Artist": "XML", "Album": "Alb"},
        {"path": tmp_path / "gone.mp3", "Name": "Gone"},
        {"path": a, "raw_location": "http://example.invalid/stream", "Name": "Stream"},
    ], music_folder=tmp_path / "iTunes Media")
    assert is_itunes_xml(xml) and not is_itunes_xml(a)
    lib = parse_itunes_library(xml)
    assert len(lib.tracks) == 2 and lib.missing == 1 and lib.other == 1
    assert lib.music_folder == (tmp_path / "iTunes Media").resolve()
    r = importer.scan([], itunes=lib, itunes_xml=str(xml))
    by = {Path(i.path).name: i for i in r.items}
    assert (by["01 a.flac"].tags.title, by["01 a.flac"].tags.artist, by["01 a.flac"].tags.year) == (
        "From XML", "XML Artist", 1999)
    assert by["02 b#1 [x].wav"].tags.title == "B tag"                 # the file's own tag wins
    assert by["01 a.flac"].added_at.startswith("2020-01-02T03:04:05")
    res = importer.run(r, "link")
    assert all(x.mode == "itunes" for x in res.added)
    assert res.folders == [str((tmp_path / "iTunes Media").resolve())]   # the Music Folder, not each album


def test_itunes_bad_files(tmp_path):
    with pytest.raises(ITunesLibraryError):
        parse_itunes_library(tmp_path / "nope.xml")
    (tmp_path / "bad.xml").write_text("<plist><dict><key>x</key></dict>")
    with pytest.raises(ITunesLibraryError):
        parse_itunes_library(tmp_path / "bad.xml")
    if os.name == "nt":
        assert file_url_to_path("file:///C:/Music/a%20b%23.mp3") == Path("C:/Music/a b#.mp3")
        assert file_url_to_path("file://server/share/x.mp3") == Path("//server/share/x.mp3")
    assert file_url_to_path("http://x/y.mp3") is None


# ---- player.db v2 + rescan -------------------------------------------------------------------------------------------------------
@windows_only
def test_player_db_library_rows_folders_and_pending(src):
    db = PlayerDB()
    r = scan([src])
    res = importer.run(r, "link", on_rows=lambda rows, fx: db.add_library(rows))
    rows = db.library_rows()
    assert len(rows) == 5 and all(x.id for x in rows) and {x.key for x in rows} == {x.key for x in res.added}
    first_id, first_added = rows[0].id, rows[0].added_at
    db.add_library([LibRow(**{**rows[0].__dict__, "title": "Changed", "added_at": ""})])     # same file: updated
    again = db.library_rows()
    assert len(again) == 5 and again[0].id == first_id and again[0].title == "Changed"
    assert again[0].added_at == first_added
    db.add_folders([(str(src), "link"), (str(src).upper(), "link")])
    assert db.folders() == [(str(src), "link")]
    gone = db.remove_library({rows[1].key})
    assert [g.path for g in gone] == [rows[1].path] and len(db.library_rows()) == 4
    db.remove_folder(str(src))
    assert db.folders() == []
    db.add_deck_pending(["C:/x", "c:\\X"], "locked")
    db.add_deck_pending(["C:/x"], "locked")
    assert db.deck_pending() == ["C:/x"]
    assert db.conn.execute("SELECT attempts FROM deck_pending").fetchone()[0] == 3
    db.clear_deck_pending(["C:/X"])
    assert db.deck_pending() == []
    db.close()


def test_version_1_file_migrates_to_2_and_keeps_its_rows():
    import sqlite3

    from moum_player.library import player_db as pdbm

    f = paths.app_data_dir() / "player.db"
    c = sqlite3.connect(f)
    for stmt in pdbm._MIGRATIONS[1].split(";"):
        if stmt.strip():
            c.execute(stmt)
    c.execute("INSERT INTO tracks (path_key, path, title, updated_at) VALUES ('k', 'C:/a.flac', 'Kept', 'now')")
    c.execute("PRAGMA user_version=1")
    c.commit()
    c.close()
    db = PlayerDB()
    assert db.conn.execute("PRAGMA user_version").fetchone()[0] == P_VERSION and db.writable
    assert db.conn.execute("SELECT title FROM tracks").fetchone()[0] == "Kept" and db.library_rows() == []
    db.close()


def test_unavailable_player_db_still_has_every_table(monkeypatch):
    db = PlayerDB()
    db._fallback("test")
    db.add_library([LibRow(path="C:/m/a.flac", title="x")])
    assert len(db.library_rows()) == 1 and db.unavailable
    db.close()


def test_rescan_flags_missing_rereads_changed_and_skips_unchanged(src):
    r = scan([src])
    res = importer.run(r, "link")
    rows = res.added
    (src / "single.wav").unlink()
    make_song(src / "Album A" / "t1.flac", "Song 1 (remaster)", "Alpha", "Album A", track=1, value=0.7)
    st = os.stat(src / "Album A" / "t1.flac")
    os.utime(src / "Album A" / "t1.flac", (st.st_atime, st.st_mtime + 5))
    out = importer.rescan(rows)
    assert out.checked == 5 and out.unchanged == 3
    assert [Path(x.path).name for x in out.missing] == ["single.wav"] and out.missing[0].missing
    assert [x.title for x in out.updated] == ["Song 1 (remaster)"]
    # the missing file is back: it is read again and no longer flagged
    make_song(src / "single.wav", "Lone", "Beta")
    out2 = importer.rescan([out.missing[0]])
    assert out2.updated and not out2.updated[0].missing


def test_index_and_path_keys(tmp_path):
    p = str(tmp_path / "A" / "b.flac")
    idx = LibraryIndex([(p, "T", "A", "Al", 100.0)])
    assert path_key(p.upper()) in idx.keys if os.name == "nt" else True
    assert idx.matches(importer.signature("t", " a ", "AL"), 100.6) == [p]
    assert idx.matches(importer.signature("t", "a", "al"), 103.0) == []
