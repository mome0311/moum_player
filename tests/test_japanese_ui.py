"""The Japanese UI is Japanese all over (decision Y): menus, sidebar headings, page headings, Settings tabs
and rows, column headers, panels. Only proper nouns / format names / shortcuts stay as they are.
Offscreen Qt, NullOutput, tmp data only."""
import re

from PySide6.QtWidgets import QApplication, QWidget

from moum_player.ui import i18n
from test_p2_ui import build
from test_ui_sources import _lib, _with_source

# words that are allowed to stay Latin in the Japanese UI (proper nouns, format names, key names, units)
ALLOWED = {
    "moum", "player", "deck", "rekordbox", "Traktor", "iTunes", "MusicBrainz", "AIFF", "WAV", "FLAC", "ALAC", "MP3",
    "AAC", "M4A", "OGG", "BPM", "USB", "XML", "NML", "DB", "PC", "ffmpeg", "CD", "kbps", "Ctrl", "Alt", "Shift", "F",
    "Enter", "Del", "Esc", "Tab", "MB", "GB", "KB", "exFAT", "NTFS", "Windows", "Mac", "GNU", "GPL", "OK", "DJ",
    "Bandcamp", "Beatport", "Store", "Cue", "MOUM", "DECK", "MOUM_USB", "ReplayGain", "Library", "xml", "Music",
    "Apple", "Inter", "Tight", "SIL", "Open", "Font", "License", "v", "s", "h", "min", "ID3", "JPEG", "PNG", "Cover",
    "Art", "Archive", "File", "Storage", "Workspace", "Track", "Collection", "Import", "Another", "Apple", "Lossless",
    "The", "feat", "MP", "flac", "wav", "aiff", "mp", "exe", "zip", "org", "HTTPS", "TOC", "Delete", "Browser", "Tree", "Search", "API", "HDD", "SQLite", "db", "nml", "Auto", "gain", "iTunes", "Alb", "Space", "Deezer", "Text", "AccurateRip", "ID", "WASAPI", "GitHub", "original", "Remix",
}


def latin_words(text: str) -> set[str]:
    if re.search(r"[A-Za-z]:[\/]|^/|\\", text or ""):          # a file path: data, not a label
        return set()
    return {w for w in re.findall(r"[A-Za-z][A-Za-z_]+", text or "") if w not in ALLOWED}


def shown_texts(root):
    """Every visible text of `root` (labels, buttons, headings, tooltips, placeholders)."""
    out = []
    for w in [root] + root.findChildren(QWidget):
        if not w.isVisibleTo(root):
            continue
        for get in ("text", "placeholderText"):
            f = getattr(w, get, None)
            if callable(f):
                try:
                    t = f()
                except TypeError:
                    continue
                if isinstance(t, str):
                    out.append(t)
        if hasattr(w, "lines") and callable(w.lines):
            out += [x for x in w.lines() if isinstance(x, str)]
        out.append(w.toolTip())
        out.append(w.accessibleName())
    return out


def test_menus_sidebar_settings_tabs_and_columns_have_no_english(qtbot, tmp_path, deck_db_path):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    _with_source(win)
    win.set_language("ja")
    QApplication.processEvents()
    leaks = []
    # menu bar titles and every menu item
    for t in win.menubar.titles:
        leaks += [("menu title", t.text())] if latin_words(t.text()) else []
    for name, menu in win.menubar.menus.items():
        for a in menu.actions():
            if latin_words(a.text()):
                leaks.append((f"menu {name}", a.text()))
    # sidebar headings and rows
    sb = win.sidebar
    for row in list(sb.nav.values()) + list(sb.src_rows.values()):
        if latin_words(row.text()):
            leaks.append(("sidebar row", row.text()))
    from moum_player.ui.widgets import Text
    for tx in sb.findChildren(Text):
        if latin_words(tx.text()):
            leaks.append(("sidebar text", tx.text()))
    # page headings
    for v in ("songs", "albums", "artists", "playlists"):
        win.set_view(v)
        QApplication.processEvents()
        l1, l2 = win.page.heading.lines()
        for s in (l1, l2):
            if latin_words(s):
                leaks.append((f"heading {v}", s))
    win.set_view("songs")
    # column headers
    for c, label in win.page.songs.header._labels.items():
        if latin_words(label):
            leaks.append(("column", label))
    # Settings tabs
    win.open_settings("general")
    sp = win.settings_panel()
    for b in sp.nav.values():
        if latin_words(b.text()):
            leaks.append(("settings tab", b.text()))
    assert not leaks, leaks


def test_every_page_and_panel_in_japanese_has_every_text(qtbot, tmp_path, deck_db_path):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    _with_source(win)
    win.set_language("ja")
    i18n.clear_missing()
    QApplication.processEvents()
    leaks = set()

    def look(label, root):
        for t in shown_texts(root):
            if latin_words(t):
                leaks.add((label, t[:70]))

    for v in ("songs", "albums", "artists", "playlists"):
        win.set_view(v)
        win.grab()
        look(v, win.centralWidget())
    win.open_source("bandcamp")
    for sv in ("songs", "albums", "artists"):
        win.set_source_view(sv)
        win.grab()
    look("source", win.centralWidget())
    win.open_album(next(iter(win.cache._album_by_key)))
    win.grab()
    look("album", win.centralWidget())
    win.open_artist("A1")
    win.grab()
    look("artist", win.centralWidget())
    win.set_view("songs")
    win._columns_menu()
    QApplication.processEvents()
    if getattr(win, "_open_popup", None) is not None:
        win._open_popup.close()
    for k in ("keys", "about"):
        win.open_settings(k)
        win.grab()
    for key in ("general", "playback", "library", "deck", "tags", "online", "export", "advanced"):
        win.open_settings(key)
        QApplication.processEvents()
        win.settings_panel().grab()
        look("settings/" + key, win.settings_panel())
    win.close_settings_window()
    win.edit_track(win.cache.tracks[0])
    win.grab()
    look("edit", win.overlay)
    win.close_overlay()
    win.edit_tracks(win.cache.tracks[:2]) if hasattr(win, "edit_tracks") else None
    win.close_overlay()
    win.open_export()
    win.grab()
    look("export", win.overlay)
    win.close_overlay()
    win.toggle_mini()
    QApplication.processEvents()
    if win.mini is not None:
        look("mini", win.mini)
    win.toggle_mini()
    for opener in ("open_merge_artists", "open_organise", "open_tidy_remixes", "open_write_tags", "open_undo_tags", "open_duplicates",
                   "open_relink", "open_find_covers", "open_complete_tags", "open_fix_garbled", "open_notices"):
        getattr(win, opener)()
        win.wait_jobs()                                  # a panel with a running job cannot be closed
        QApplication.processEvents()
        if win.overlay is not None:
            win.overlay.grab()
            look(opener, win.overlay)
        win.close_overlay()
        if win.overlay is not None:                      # still busy: cancel and let it finish
            win.wait_jobs()
            QApplication.processEvents()
            win.close_overlay()
        win.overlay = None
    win.show_toast(i18n.tr("Nothing is playing"))
    assert i18n.missing() == set()
    assert not leaks, chr(10).join(f"{a}: {b}" for a, b in sorted(leaks))


def test_menus_open_in_japanese(qtbot, tmp_path, deck_db_path):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    win.set_language("ja")
    for name in ("File", "Edit", "View", "Controls", "Help"):
        win.menubar.open_menu(name)
        assert win.menubar._open == name
        win.menubar.menus[name].hide()
        QApplication.processEvents()
    win.open_menu_from_keyboard("File")
    assert win.menubar._open == "File"
    win.menubar.menus["File"].hide()
    QApplication.processEvents()
    assert win.menubar._open is None


def test_english_mode_is_unchanged(qtbot, tmp_path, deck_db_path):
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    assert [t.text() for t in win.menubar.titles] == ["File", "Edit", "Song", "View", "Library", "Controls", "Help"]
    assert [r.text() for r in win.sidebar.nav.values()] == ["Songs", "Albums", "Artists", "Playlists"]
    assert [b.text() for b in (win.open_settings("general") or win.settings_panel()).nav.values()][:3] == [
        "General", "Playback", "Library"]
    assert win.page.songs.header._labels["title"] == "TITLE"


def test_no_japanese_label_is_cut_off(qtbot, tmp_path, deck_db_path):
    """A translated label that is wider than its box would be elided ("…"): menus, tabs, headings, rows, pills
    must have room for the Japanese text at display size 100 and 125 %."""
    from PySide6.QtGui import QFontMetricsF

    from moum_player.ui.i18n_ja import JA
    from moum_player.ui.settings_panel import SECTIONS, TabButton
    from moum_player.ui.theme import px
    from moum_player.ui.widgets import Heading, Text

    known = set(JA.values())
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    _with_source(win)
    win.set_language("ja")
    cut = set()
    seen = [0]

    def check(label, root):
        for w in root.findChildren(Text):
            t = w.shown()
            if t in known and w.isVisibleTo(root) and w.width() > 0:
                seen[0] += 1
                need = QFontMetricsF(w.font()).horizontalAdvance(t)
                if need > w.width() + 1:
                    cut.add(f"{label}: '{t}' needs {need:.0f}px, has {w.width()}")
        for w in root.findChildren(TabButton):
            need = QFontMetricsF(w.font()).horizontalAdvance(w.text())
            if need > w.width() - px(8):
                cut.add(f"{label}: tab '{w.text()}' needs {need:.0f}px, has {w.width()}")

    for zoom in (100, 125):
        win.set_zoom(zoom)
        win.resize(max(1280, px(1100)), max(800, px(700)))
        QApplication.processEvents()
        for v in ("songs", "albums", "artists", "playlists"):
            win.set_view(v)
            QApplication.processEvents()
            check(f"z{zoom} {v}", win.centralWidget())
        for key, _l in SECTIONS:
            win.open_settings(key)
            QApplication.processEvents()
            check(f"z{zoom} settings/{key}", win._settings_win)
        win.close_settings_window()
        win.edit_track(win.cache.tracks[0])
        QApplication.processEvents()
        check(f"z{zoom} edit", win.overlay)
        win.close_overlay()
        win.open_export()
        QApplication.processEvents()
        check(f"z{zoom} export", win.overlay)
        win.close_overlay()
    assert seen[0] > 50                                  # the check really looked at labels
    assert not cut, "\n".join(sorted(cut))
