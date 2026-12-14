"""CD-Text: the pack parser (synthetic pack bytes, no drive), the IOCTL answer's header, and what the Import CD window
does with it (fills what MusicBrainz leaves empty; a drive that errors is just "no CD-Text")."""
from __future__ import annotations

from moum_player.library import cd_meta, cdrom


def pack(ptype: int, track: int, seq: int, text: bytes, block: int = 0, dbcc: bool = False) -> bytes:
    """One 18-byte pack: type | track | sequence | DBCC + block + character position | 12 text bytes | CRC (zeros)."""
    assert len(text) <= 12
    return bytes([ptype, track, seq, (0x80 if dbcc else 0) | (block << 4)]) + text.ljust(12, b"\x00") + b"\x00\x00"


def stream_packs(ptype: int, first_track: int, data: bytes, seq0: int, block: int = 0, dbcc: bool = False):
    """Cut `data` into 12-byte packs like a disc does (the track field = the track of the first string starting in it)."""
    out, track, seq = [], first_track, seq0
    for off in range(0, len(data), 12):
        chunk = data[off:off + 12]
        out.append(pack(ptype, track, seq, chunk, block, dbcc))
        track += chunk.count(b"\x00") // (2 if dbcc else 1)
        seq += 1
    return out


def size_info(charset: int, seq: int, block: int = 0) -> bytes:
    return pack(cdrom.PACK_SIZE_INFO, 0, seq, bytes([charset, 1, 3, 0]), block)


def test_iso_8859_1_titles_and_performers_with_a_title_across_packs():
    long_title = "A Very Long Album Title"                       # 23 bytes: three packs
    titles = long_title.encode("latin-1") + b"\x00" + "Café".encode("latin-1") + b"\x00" + b"Two\x00" + b"Three\x00"
    performers = b"The Artist\x00" + b"\t\x00" + b"Guest\x00" + b"\t\x00"
    packs = stream_packs(cdrom.PACK_TITLE, 0, titles, 0) + stream_packs(cdrom.PACK_PERFORMER, 0, performers, 3)
    packs.append(size_info(0, len(packs)))
    t = cdrom.parse_cdtext(b"".join(packs))
    assert t.album == long_title and t.album_artist == "The Artist"
    assert t.titles == {1: "Café", 2: "Two", 3: "Three"}
    assert t.artists == {1: "The Artist", 2: "Guest", 3: "Guest"}          # a lone TAB = same as the previous one


def test_japanese_ms_jis_is_decoded_as_cp932():
    album, t1, t2 = "ブラット", "360", "ギルト・トリップ"
    data = b"".join(s.encode("cp932") + b"\x00\x00" for s in (album, t1, t2))      # double byte: two NULs end a string
    perf = b"".join(s.encode("cp932") + b"\x00\x00" for s in ("チャーリーXCX", "\t\t"))      # double byte TAB: two bytes
    packs = (stream_packs(cdrom.PACK_TITLE, 0, data, 0, dbcc=True)
             + stream_packs(cdrom.PACK_PERFORMER, 0, perf, 4, dbcc=True))
    packs.append(size_info(0x80, len(packs)))
    t = cdrom.parse_cdtext(b"".join(packs))
    assert t.album == album and t.titles == {1: "360", 2: "ギルト・トリップ"}
    assert t.album_artist == "チャーリーXCX" and t.artists == {1: "チャーリーXCX"}


def test_a_cp932_trail_byte_is_not_a_terminator():
    # 0x5C-ish trail bytes and single-byte text mixed in one title: only real NULs split
    title = "表紙ABC"
    packs = stream_packs(cdrom.PACK_TITLE, 0, title.encode("cp932") + b"\x00" + "ソ".encode("cp932") + b"\x00", 0)
    packs.append(size_info(0x80, 5))
    t = cdrom.parse_cdtext(b"".join(packs))
    assert t.album == title and t.titles == {1: "ソ"}


def test_only_the_first_block_is_read_and_the_rest_is_ignored():
    first = stream_packs(cdrom.PACK_TITLE, 0, b"English\x00One\x00", 0, block=0)
    second = stream_packs(cdrom.PACK_TITLE, 0, "日本語".encode("cp932") + b"\x00" + b"X\x00", 0, block=1)
    t = cdrom.parse_cdtext(b"".join(second + first + [size_info(0, 9, 1)]))     # block 1 listed first on the disc
    assert t.album == "English" and t.titles == {1: "One"}


def test_no_cdtext_gives_none_and_other_pack_types_are_ignored():
    assert cdrom.parse_cdtext(b"") is None
    assert cdrom.parse_cdtext(b"\x00" * 36) is None                               # not packs
    only_other = pack(0x8E, 0, 0, b"494367440291")                                # the UPC / EAN pack: not text we use
    assert cdrom.parse_cdtext(only_other) is None
    empty_title = b"".join(stream_packs(cdrom.PACK_TITLE, 0, b"\x00\x00", 0))
    assert cdrom.parse_cdtext(empty_title) is None                                # packs without any text


def test_the_ioctl_answer_has_a_four_byte_header():
    packs = b"".join(stream_packs(cdrom.PACK_TITLE, 0, b"Album\x00Song\x00", 0))
    buf = (len(packs) + 2).to_bytes(2, "big") + b"\x00\x00" + packs + b"\xff" * 8      # junk after the length is ignored
    t = cdrom.parse_cdtext_toc(buf)
    assert t.album == "Album" and t.titles == {1: "Song"}
    assert cdrom.parse_cdtext_toc(b"\x00\x02") is None


# ---- using it ------------------------------------------------------------------------------------------------------
def _text() -> cdrom.CdText:
    return cdrom.CdText("Disc Album", "Disc Artist", {1: "Disc One", 2: "Disc Two"}, {1: "Disc Artist", 2: "Guest"})


def test_cdtext_fills_a_blank_release_and_leaves_the_artist_of_the_album_out_of_the_tracks():
    toc = cdrom.make_toc([0, 300, 600], 900)
    rel = cd_meta.apply_cdtext(cd_meta.blank_release(toc), _text())
    assert (rel.title, rel.artist) == ("Disc Album", "Disc Artist") and rel.source == "blank"
    assert [(t.title, t.artist) for t in rel.tracks] == [("Disc One", ""), ("Disc Two", "Guest"), ("", "")]
    assert cd_meta.apply_cdtext(cd_meta.blank_release(toc), None).title == ""


def test_musicbrainz_wins_and_cdtext_only_fills_empty_fields():
    toc = cdrom.make_toc([0, 300, 600], 900)
    rel = cd_meta.ReleaseMeta(title="MB Album", artist="", source="musicbrainz",
                              tracks=[cd_meta.TrackMeta(1, "MB One", ""), cd_meta.TrackMeta(2, "", ""),
                                      cd_meta.TrackMeta(3, "MB Three", "")])
    cd_meta.apply_cdtext(rel, _text())
    assert (rel.title, rel.artist) == ("MB Album", "Disc Artist")
    assert [(t.title, t.artist) for t in rel.tracks] == [("MB One", ""), ("Disc Two", "Guest"), ("MB Three", "")]
    assert toc is not None
