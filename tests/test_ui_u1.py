"""U1: layout of the mock-up (sizes at 100 % and other display sizes), song list columns, grid / list,
album detail, filters, empty / no-results pages, menus, Up next panel, artwork, frame hit-testing.
Offscreen Qt, synthetic data in tmp, NullOutput."""
import json

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage

from conftest import register_cjk_fonts
from moum_player import paths
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.library.models import OK, LibraryData, Track
from moum_player.settings import DEFAULTS, Settings
from moum_player.ui import artwork_cache as ac
from moum_player.ui import i18n, theme
from moum_player.ui.main_window import MainWindow
from moum_player.ui.song_list import COLUMNS, layout_columns, visible_columns
from synth import make_deck_db, random_tracks, write_audio


@pytest.fixture
def lib(tmp_path, deck_db_path):
    music = tmp_path / "music"
    music.mkdir()
    tracks = []
    for i in range(6):
        f = write_audio(music / f"{i}.wav", 800, 8000, value=0.0, subtype="PCM_16")
        tracks.append({"rel_path": str(f), "title": f"Song {i}", "artist": "Alpha" if i < 4 else "Beta",
                       "album": "First Album" if i < 3 else "Second", "duration_sec": 200.0 + i,
                       "track_number": 3 - i % 3, "year": 2020, "bpm": 120.0 + i, "musical_key": "8A",
                       "genre": "House", "file_format": "wav"})
    tracks += random_tracks(60, root=str(music / "x"))
    make_deck_db(deck_db_path, tracks, [("Mix", [3, 1, 2]), ("Warm-up", [4, 5])])
    return music


def _settings_with_queue_open():
    """The UI tests were written with Up next shown; the app now starts with it hidden. Unless a test saved
    its own choice, show it."""
    settings = Settings()
    saved_file = paths.settings_path()
    saved_keys = json.loads(saved_file.read_text(encoding="utf-8")) if saved_file.exists() else {}
    if "queue_open" not in saved_keys:
        settings.set("queue_open", True)
    return settings


def build(qtbot, settings=None, size=(1440, 900)):
    register_cjk_fonts()
    shown = settings is None
    if settings is None:
        settings = _settings_with_queue_open()
    win = MainWindow(settings, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False),
                     device_lister=lambda: [])
    qtbot.addWidget(win)
    win.setMinimumSize(0, 0)
    win.resize(*size)
    if shown and win.settings.get("queue_open"):
        win.set_queue_open(True)       # the window starts with the queue closed (review U-4); these tests want it
    win.show()
    qtbot.waitExposed(win)
    return win


# ---- layout ---------------------------------------------------------------------------------------------
def test_layout_sizes_match_the_mockup_at_100(qtbot, lib):
    win = build(qtbot)
    assert win.sidebar.width() == 232 and win.queue_panel.width() == 320
    assert win.transport.height() == 104 and win.menubar.height() == 32
    assert win.page.search_box.height() == 40 and win.page.search_box.width() == 340
    assert win.songs_pane.sizeHintForRow(0) == 40
    # paddings: window 16, gap 16 (sidebar starts 16 from the left, play bar ends 16 above the bottom)
    assert win.sidebar.mapTo(win, QPoint(0, 0)).x() == 16
    tb = win.transport.mapTo(win, QPoint(0, win.transport.height()))
    assert tb.y() == win.height() - 16
    assert win.sidebar.mapTo(win, QPoint(0, 0)).y() == 54           # 10 + 32 + 12 (mock: -6 / -4 margins)


def test_display_size_scales_contents_not_window(qtbot, lib):
    win = build(qtbot)
    before = win.size()
    win.set_zoom(125)
    assert win.size() == before
    assert win.sidebar.width() == 290 and win.transport.height() == 130 and win.songs_pane.sizeHintForRow(0) == 50
    assert Settings().get("display_scale") == 125 and not hasattr(win.menubar, "zoom")   # U-13: View / Settings only
    win.step_zoom(1)                                                   # already the largest
    assert theme.zoom_pct() == 125
    win.step_zoom(-1)
    assert theme.zoom_pct() == 110
    win.actions_by_name["zoom_reset"].trigger()
    assert theme.zoom_pct() == 100 and win.sidebar.width() == 232
    win.set_zoom(80)
    assert win.sidebar.width() == round(232 * 0.8) and win.queue_panel.width() == 256
    win.grab()                                                         # paints at 80 %
    win.set_zoom(100)


def test_display_size_survives_restart_and_keeps_state(qtbot, lib):
    win = build(qtbot)
    win.search.setText("song")
    win.refresh()
    win.set_view("albums")
    win.set_zoom(90)
    assert win.page.page() == "grid" and theme.zoom_pct() == 90
    win.close()
    win2 = build(qtbot)
    assert theme.zoom_pct() == 90 and win2.sidebar.width() == round(232 * 0.9) and win2.view == "albums"


def test_queue_panel_toggle_and_auto_hide_when_narrow(qtbot, lib):
    win = build(qtbot)
    assert win.queue_panel.isVisible()
    win.actions_by_name["show_queue"].trigger()                       # Ctrl Q
    assert not win.queue_panel.isVisible() and win.settings.get("queue_open") is False
    assert not win.transport.queue_btn.isChecked()
    win.transport.queue_btn.click()
    assert win.queue_panel.isVisible() and win.queue_open
    win.resize(1120, 800)                                             # too narrow for 232 + list + 320
    qtbot.waitUntil(lambda: not win.queue_panel.isVisible(), timeout=2000)
    assert win.queue_open                                             # preference kept
    win.resize(1440, 900)
    qtbot.waitUntil(lambda: win.queue_panel.isVisible(), timeout=2000)


# ---- song list ------------------------------------------------------------------------------------------------
def test_column_grid_like_css():
    theme.set_zoom(100)
    cols = visible_columns({"album": True, "bpm": True, "key": True, "src": False, "added": False})
    assert [c[0] for c in cols] == ["n", "title", "artist", "album", "time", "bpm", "key"]
    lay = layout_columns(cols, 1000)
    fixed = 36 + 52 + 48 + 40
    free = 1000 - fixed - 14 * 6
    widths = {c[0]: w for c, _x, w in lay}
    assert widths["n"] == 36 and widths["time"] == 52
    assert abs(widths["title"] - free * 2.2 / 5.0) < 1e-6 and abs(widths["album"] - free * 1.4 / 5.0) < 1e-6
    assert abs(lay[-1][1] + lay[-1][2] - 1000) < 1e-6                 # fills the row exactly
    assert "album" not in [c[0] for c in visible_columns({"album": True}, album_mode=True)]     # M1
    assert [c[1] for c in COLUMNS] == ["#", "TITLE", "ARTIST", "ALBUM", "GENRE", "YEAR", "ALBUM ARTIST", "COMPOSER",
                                       "COMMENT", "FORMAT", "TIME", "BPM", "KEY", "SOURCE", "ADDED", "LABEL", "CAT#", "PURCHASED", "PRICE", "PLAYS", "LAST PLAYED", "SKIPS",
                                       "RATING"]


def test_columns_popover_toggles_and_persists(qtbot, lib):
    win = build(qtbot)
    win._columns_menu()
    menu = win._open_popup
    labels = [a.text() for a in menu.actions()]
    assert labels == ["Album", "Genre", "Year", "Album artist", "Composer", "Comment", "File format", "BPM", "Key", "Source", "Added", "Label", "Catalog #", "Purchased", "Price", "Plays",
                      "Last played", "Skips", "Rating"]
    assert [a.isChecked() for a in menu.actions()] == [True, False, False, False, False, False, False, True, True, False, True,
                                                        False, False, False, False,
                                                        False, False, False, False]     # Source / purchase / plays off
    menu.actions()[9].trigger()
    assert win.cols["src"] and win.settings.get("columns")["src"] is True
    assert "src" in [c[0] for c in win.songs_pane.columns()]
    menu.actions()[0].trigger()
    assert "album" not in [c[0] for c in win.songs_pane.columns()]
    menu.close()


def test_songs_numbering_header_and_playing_marker(qtbot, lib):
    win = build(qtbot)
    v = win.songs_pane
    assert v.tmodel.numbered and win.sort_key == "artist"            # mock-up default order
    arts = [t.artist.casefold() for t in v.tmodel.tracks]
    assert arts == sorted(arts)
    emitted = []
    v.tmodel.dataChanged.connect(lambda a, b: emitted.append((a.row(), b.row())))
    v.activated_row.emit(2)
    assert len(emitted) == 1 and emitted[0] == (2, 2)                # only the changed row repaints
    assert v.tmodel.current_id == v.tmodel.tracks[2].id
    assert win.page.heading.lines()[0] == "Songs" and win.page.heading.lines()[1].startswith("66 songs")
    win.grab()


# ---- grid / list ----------------------------------------------------------------------------------------------------
def test_grid_has_minmax_168_columns_and_list_mode(qtbot, lib):
    win = build(qtbot)
    win.set_view("albums")
    g = win.grid
    w = g.width() - 40 - 6
    n = (w + 18) // (168 + 18)
    assert n >= 3 and abs(g.card_width() - (w - 18 * (n - 1)) / n) < 1e-6
    r0, r1 = g.visualRect(g.cmodel.index(0)), g.visualRect(g.cmodel.index(1))
    assert r0.y() == r1.y() and abs((r1.x() - r0.x()) - (g.card_width() + 18)) <= 1   # gap 18
    assert g.verticalScrollBar().maximum() >= 0
    win.page.seg.changed.emit("list")
    assert g.mode == "list" and win.settings.get("grid_mode") == "list" and g.sizeHintForRow(0) == 56
    win.grab()
    win.set_grid_mode("grid")
    win.set_view("artists")
    assert all(c.circle for c in g.cmodel.cards) and g.cmodel.cards[0].sub.endswith("songs")
    win.set_view("playlists")
    assert [c.title for c in g.cmodel.cards] == ["Mix", "Warm-up"] and g.cmodel.cards[0].meta == "Read-only"
    win.grab()


def test_album_detail_hero_order_and_back(qtbot, lib):
    win = build(qtbot)
    win.set_view("albums")
    card = next(c for c in win.grid.cmodel.cards if c.title == "First Album")
    win._card_activated(card)
    assert win.page.page() == "album" and win.page.back_btn.isVisible()
    assert not win.page.heading.isVisible()                 # U-16: only the back button; the hero has the name
    hero = win.page.album.hero
    assert hero.heading.lines() == ("First Album", "Alpha") and hero.kicker.text() == "Album · WAV"
    assert hero.meta.text() == "2020 · House · 3 songs, 10 min"
    v = win.album_pane
    assert [t.track_number for t in v.tmodel.tracks] == [1, 2, 3]       # track order, fixed
    assert not v.tmodel.numbered and not win.page.album.songs.header.sortable    # M2: no arrow
    assert "album" not in [c[0] for c in v.columns()]                  # M1
    hero.play_btn.click()
    assert win.engine.queue.current.track_id == v.tmodel.tracks[0].id
    win._album_menu()
    assert [a.text() for a in win._open_popup.actions() if not a.isSeparator()] == \
        ["Play", "Play next", "Add to queue", "Add to playlist", "Edit album info…", "Change artwork…", "Find cover online…",
         "Look up album info online…",
         "Show in folder"]
    win._open_popup.close()
    win.grab()
    win.page.back_btn.click()
    assert win.page.page() == "grid" and win.filter is None


def test_artist_chip_playlist_sidebar_and_view_shortcuts(qtbot, lib):
    win = build(qtbot)
    win.open_artist("Beta")
    assert win.page.chip.isVisible() and win.page.chip.text() == "Artist: Beta"
    assert {t.artist for t in win.songs_pane.tmodel.tracks} == {"Beta"}
    win.page.chip.click()
    assert win.filter is None and win.songs_pane.tmodel.rowCount() == 66
    mix = next(p for p in win.cache.playlists if p.name == "Mix")
    win.sidebar.playlist_rows[mix.id].click()
    assert win.page.heading.lines()[0] == "Mix" and win.sidebar.playlist_rows[mix.id].selected
    assert not win.page.songs.header.sortable
    win.actions_by_name["view_artists"].trigger()                     # Ctrl 3
    assert win.view == "artists" and win.filter is None and win.sidebar.nav["artists"].selected
    assert win.sidebar.nav["songs"].count == "66"


def test_no_results_and_empty_library_pages(qtbot, lib, deck_db_path):
    win = build(qtbot)
    win.search.setText("zzzz")
    win.refresh()
    assert win.page.page() == "zero" and win.page.zero.heading.lines() == ("No results", "“zzzz”")
    win.page.zero.clear_btn.click()
    win.refresh()
    assert win.page.page() == "songs" and win.search.text() == ""
    win.close()
    deck_db_path.unlink()
    make_deck_db(deck_db_path, [])
    win2 = build(qtbot)
    assert win2.page.page() == "empty" and win2.banner.isHidden()
    assert win2.page.empty.add_btn.isEnabled()                       # P2: Add folder… works
    assert win2.page.empty.files_btn.isEnabled() and win2.page.empty.cd_btn.toolTip()
    assert win2.transport.now_title() == "Nothing playing"


# ---- menus ------------------------------------------------------------------------------------------------------------
def test_menu_bar_items_and_states(qtbot, lib):
    win = build(qtbot)
    names = {n: [a.text().split("\t")[0] for a in m.actions() if not a.isSeparator()]
             for n, m in win.menubar.menus.items()}
    assert names["File"] == ["New playlist…", "Add folder…", "Add files…", "Import CD…",
                             "Export library…", "Export again…", "Settings…", "Exit"]
    # UX review U-1 / U-3: Edit is the plain editing, Song the selected songs, Library the tools
    assert names["Edit"] == ["Find", "Select all", "Copy"]
    assert names["Song"] == ["Edit properties…", "Rating", "Show in folder", "Remove from library"]
    assert {"Merge artist names…", "Organise files…", "Find duplicates…", "Find missing files…", "Fix garbled tags…",
            "Reload the list", "Check the files again"} <= set(names["Library"])
    assert names["View"][:4] == ["Songs", "Albums", "Artists", "Playlists"] and names["View"][-1] == "Mini player"
    assert "Show the song playing" in names["View"]
    assert names["Controls"][:3] == ["Play", "Next", "Previous"] and "Repeat one" in names["Controls"]
    assert names["Help"] == ["Keyboard shortcuts", "Third-party notices", "Copy last startup timings",
                             "Open startup log folder", "About moum player"]
    rating = win._rating_menu
    assert [a.text().split("\t")[0] for a in rating.actions()] == ["★★★★★", "★★★★", "★★★", "★★", "★", "No stars"]
    A = win.actions_by_name
    assert A["export"].isEnabled() and A["export_again"].isEnabled()      # both open the Export panel
    assert A["play"].shortcut().toString() == "Space" and A["show_queue"].shortcut().toString() == "Ctrl+Alt+U"
    assert not A["dark"].shortcuts() and A["show_playing"].shortcut().toString() == "Ctrl+L"
    win.menubar.open_menu("View")
    view = win.menubar.menus["View"]
    assert view.isVisible() and A["view_songs"].isChecked() and A["zoom_reset"].isChecked()
    win.menubar.open_menu("Controls")                                 # switching closes the other
    assert not view.isVisible() and win.menubar.menus["Controls"].isVisible()
    win.menubar.menus["Controls"].close()
    A["shuffle"].trigger()
    assert win.engine.queue.shuffle and win.shuffle_btn.isChecked()
    A["repeat_one"].trigger()
    assert win.engine.queue.repeat == "one"


def test_find_focuses_search_and_escape_clears(qtbot, lib):
    win = build(qtbot)
    win.activateWindow()
    win.actions_by_name["find"].trigger()
    assert win.search.hasFocus() or QApplicationFocusUnavailable()
    win.search.setText("song 1")
    qtbot.keyClick(win.search, Qt.Key.Key_Escape)
    assert win.search.text() == ""


def QApplicationFocusUnavailable():      # offscreen windows may not take focus on every runner
    from PySide6.QtWidgets import QApplication

    return QApplication.focusWidget() is None


# ---- language / theme ------------------------------------------------------------------------------------------------
def test_japanese_translates_descriptions_and_labels(qtbot, lib):
    win = build(qtbot)
    win.set_language("ja")
    assert win.search.placeholderText() == "曲・アーティスト・アルバム・キーで検索"
    win.clear_up_next()
    assert "キューは空です" in win.queue_panel.empty.text()
    assert win.page.heading.lines()[0] == "曲" and win.page.columns_btn.text() == "表示項目"
    assert [a.text().split("\t")[0] for a in win.menubar.menus["File"].actions()][0] == "フォルダーを追加…"
    img = win.grab()
    assert not img.isNull()
    assert i18n.missing() == set()
    win.set_language("en")


def test_dark_theme_paints_tokens(qtbot, lib):
    win = build(qtbot)
    win.set_theme("dark")
    img = win.grab().toImage()
    # right of the foot pills (deck DB, Library check), on the sidebar's own surface
    sb = win.sidebar.mapTo(win, QPoint(win.sidebar.width() - 12, win.sidebar.height() - 60))
    assert img.pixelColor(sb).name() == theme.DARK["TILE"]
    panel = win.page.panel
    pp = panel.mapTo(win, QPoint(panel.width() // 2, panel.height() - 4))
    assert img.pixelColor(pp).name() == theme.DARK["PAPER"]
    win.set_theme("light")
    img = win.grab().toImage()
    assert img.pixelColor(sb).name() == theme.LIGHT["TILE"]


# ---- artwork -------------------------------------------------------------------------------------------------------------
def _jpeg(color="#ff0000", size=64) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice

    img = QImage(size, size, QImage.Format.Format_RGB32)
    img.fill(color)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPG")
    return bytes(ba)


def test_artwork_embedded_folder_and_none(tmp_path):
    pytest.importorskip("mutagen")
    from mutagen.flac import FLAC, Picture

    from moum_player.library.artwork import find_artwork

    d = tmp_path / "a"
    d.mkdir()
    flac = write_audio(d / "t.flac", 800, 8000, subtype="PCM_16")
    pic = Picture()
    pic.type, pic.mime, pic.data = 3, "image/jpeg", _jpeg()
    f = FLAC(str(flac))
    f.add_picture(pic)
    f.save()
    assert find_artwork(flac) == pic.data
    d2 = tmp_path / "b"
    d2.mkdir()
    wav = write_audio(d2 / "t.wav", 800, 8000, subtype="PCM_16")
    assert find_artwork(wav) is None
    (d2 / "Cover.JPG").write_bytes(_jpeg("#00ff00"))
    assert find_artwork(wav) == (d2 / "Cover.JPG").read_bytes()
    assert find_artwork(tmp_path / "missing.wav") is None


def test_artwork_cache_async_disk_and_placeholder(qtbot, tmp_path):
    from moum_player import paths

    calls = []

    def loader(path):
        calls.append(path)
        return _jpeg("#123456", 500) if path.endswith("a.wav") else None

    src = tmp_path / "m"
    src.mkdir()
    a = write_audio(src / "a.wav", 800, 8000, subtype="PCM_16")
    b = write_audio(src / "b.wav", 800, 8000, subtype="PCM_16")
    cache = ac.ArtworkCache(loader=loader)
    try:
        assert cache.cache_dir == paths.app_data_dir() / "artwork_cache"
        assert cache.pixmap(str(a), 28, 7) is None                    # loading: placeholder for now
        got = []
        cache.ready.connect(got.append)
        qtbot.waitUntil(lambda: got == [str(a)], timeout=3000)
        pm = cache.pixmap(str(a), 28, 7, dpr=2.0)
        assert pm is not None and pm.width() == 56 and pm.devicePixelRatio() == 2.0
        cache.image(str(b))
        assert cache.wait_idle(3)
        qtbot.waitUntil(lambda: cache.known(str(b)), timeout=3000)
        assert cache.pixmap(str(b), 28) is None
        files = sorted(p.suffix for p in cache.cache_dir.iterdir())
        assert files == [".jpg", ".none"]                              # never written next to the music
        assert sorted(p.name for p in src.iterdir()) == ["a.wav", "b.wav"]
    finally:
        cache.shutdown()
    cache2 = ac.ArtworkCache(loader=loader)                             # second run: from disk
    try:
        n = len(calls)
        cache2.image(str(a))
        cache2.image(str(b))
        qtbot.waitUntil(lambda: cache2.known(str(a)) and cache2.known(str(b)), timeout=3000)
        assert len(calls) == n and cache2.image(str(a)) is not None
        ph = cache2.placeholder("Low Tide Sessions", 44, 10, font_px=13)
        assert ph.width() == 44 and not ph.toImage().isNull()
    finally:
        cache2.shutdown()


def test_initials_and_placeholder_colour():
    assert theme.initials("Low Tide Sessions") == "LT" and theme.initials("Halden") == "H"
    assert theme.initials("Continue?") == "C" and theme.initials("夜に駆ける") == "夜" and theme.initials("") == ""
    assert theme.art_color("Low Tide Sessions") == theme.art_color("low tide sessions")
    assert theme.art_color("x") in theme.ART_COLORS


def test_window_uses_album_cover_once_per_album(qtbot, lib):
    win = build(qtbot)
    c = win.cache
    first = [t for t in c.tracks if t.album == "First Album"]
    assert len({c.art_path(t) for t in first}) == 1
    assert len({c.art_path(t) for t in c.tracks}) <= len(c.albums()) + 1


# ---- frame / settings ------------------------------------------------------------------------------------------------
def test_frame_hit_test_edges():
    from moum_player.platform import win_frame as wf

    assert wf.hit_edge(2, 2, 100, 100, 6) == wf.HTTOPLEFT
    assert wf.hit_edge(98, 50, 100, 100, 6) == wf.HTRIGHT
    assert wf.hit_edge(50, 99, 100, 100, 6) == wf.HTBOTTOM
    assert wf.hit_edge(50, 50, 100, 100, 6) == wf.HTCLIENT


def test_caption_areas_of_the_menu_bar(qtbot, lib):
    win = build(qtbot)
    mb = win.menubar
    empty_spot = QPoint(mb.app_label.x() - 40, mb.height() // 2)
    assert mb.is_caption(empty_spot)
    assert not mb.is_caption(mb.title("File").geometry().center())
    assert win._caption_at(mb.mapTo(win, mb.max_btn.geometry().center())) == "max"
    assert win._caption_at(mb.mapTo(win, mb.title("Edit").geometry().center())) is None
    assert win._caption_at(QPoint(400, 3)) == "caption"                  # strip above the bar


def test_new_settings_validated(tmp_path):
    import json

    from moum_player import paths

    (paths.app_data_dir() / "settings.json").write_text(json.dumps(
        {"display_scale": 333, "grid_mode": "x", "columns": {"album": False, "evil": 1, "bpm": "yes"},
         "queue_open": False}), encoding="utf-8")
    s = Settings()
    assert s.get("display_scale") == 100 and s.get("grid_mode") == "grid" and s.get("queue_open") is False
    assert s.get("columns") == {"album": False, "bpm": True, "key": True, "src": False, "added": True,
                                "genre": False, "year": False, "albumartist": False, "composer": False,
                                "comment": False, "format": False, "label": False, "cat": False, "bought": False, "price": False,
                                "plays": False, "played": False, "skips": False, "rating": False}
    assert DEFAULTS["columns"]["album"] is True                          # defaults not mutated


def test_start_maximized_is_default_and_remembered(qtbot, lib):
    assert DEFAULTS["start_maximized"] is True
    win = build(qtbot)
    win.showMaximized()
    _process_events()
    win.close()                                                          # maximized at close: stays on
    assert Settings().get("start_maximized") is True
    win2 = build(qtbot)
    win2.showNormal()
    _process_events()
    win2.close()                                                         # restored at close: remembered
    assert Settings().get("start_maximized") is False


def _process_events():
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()


def test_up_next_hidden_on_first_start(qtbot, lib):
    assert DEFAULTS["queue_open"] is False
    win = build(qtbot, Settings())                                       # a fresh settings file: the app default
    assert not win.queue_open and not win.queue_panel.isVisible()
    assert not win.transport.queue_btn.isChecked()
    win.set_queue_open(True)                                             # opening it is remembered
    assert win.queue_panel.isVisible() and win.settings.get("queue_open") is True


def test_cache_sort_keys_follow_mockup():
    from moum_player.library.cache import LibraryCache

    def mk(i, title, artist, album, no, key=""):
        return Track(id=i, path=f"C:/{i}.flac", title=title, artist=artist, album=album, track_number=no, key=key)

    c = LibraryCache(LibraryData(status=OK, tracks=[mk(1, "Z", "A", "B", 1, "8A"), mk(2, "A", "A", "B", 2),
                                                    mk(3, "M", "A", "A", 3, "1A")]))
    assert [t.id for t in c.sort(c.tracks, "artist")] == [3, 1, 2]       # artist, album, track number
    assert [t.id for t in c.sort(c.tracks, "key")] == [3, 1, 2]          # no key last
    assert [t.id for t in c.search("8a")] == [1]                         # search includes the key



def test_artwork_cache_shutdown_waits_for_inflight_loads(qtbot, tmp_path):
    """Destroying the cache while loads are in flight must not let a worker emit on a dead QObject
    (that was an intermittent access violation at test teardown)."""
    import threading
    import time

    started = threading.Event()
    release = threading.Event()
    finished = []

    def loader(path):
        started.set()
        release.wait(5)
        finished.append(path)
        return _jpeg("#123456", 300)

    files = []
    for n in "abcd":
        files.append(str(write_audio(tmp_path / f"{n}.wav", 800, 8000, subtype="PCM_16")))
    cache = ac.ArtworkCache(cache_dir=tmp_path / "c", loader=loader)
    for f in files:
        cache.image(f)                       # 2 run, 2 queued
    assert started.wait(3)
    threading.Timer(0.2, release.set).start()
    t0 = time.monotonic()
    cache.shutdown()                         # blocks until the running loads are done
    assert time.monotonic() - t0 >= 0.1
    assert len(finished) == 2 and not cache._pending
    assert cache.image(files[0]) is None     # disabled: no new load
    del cache                                # no worker is left to touch the deleted object
    import gc
    gc.collect()
    qtbot.wait(20)
