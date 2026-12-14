"""Import (P2): Add folder… / Add files… / iTunes library / drag and drop. Not in the mock-up, so it is
built from its overlay language (same as Install ffmpeg / Edit properties): 640 wide, --paper, radius 28,
padding 28, the two-line 26 px heading, --ground info boxes, settings-style rows, pill buttons.

Steps (the work runs on a worker thread - the window and playback keep running):
  scanning  find the files, read their tags, look for duplicates and garbled tags; Cancel
  review    what was found; Keep in place / Copy and organise (+ where to, layout example);
            duplicates Skip / Import; repair garbled tags; add the folders to moum deck; Cancel / Import
  running   n of N, the file at hand; Cancel (what is done stays, the unfinished copy is removed)
  done      added / skipped / failed, what happened with moum deck; Done
  empty     nothing importable was found (and why); Close
  failed    the scan could not run (unreadable iTunes XML ...); Close

The import itself is library/importer.py; the rows are stored by MainWindow (player.db has one connection,
on the UI thread); moum deck gets the folders through library/deck_link.py (worker thread, short write)."""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtCore import QSize
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from .. import paths
from ..library import deck_link, importer, single_remix
from ..library.mojibake import printable
from ..library.itunes_xml import ITunesLibraryError, parse_itunes_library
from . import theme
from .edit_dialog import _Panel
from .i18n import tr, trn
from .theme import px
from .widgets import Heading, PillButton, ProgressBar, Segmented, Text, Toggle, breakable, plain_tip

logger = logging.getLogger(__name__)

LAYOUT_LABELS = {"artist_album_track": "Artist / Album / 01 Title", "artist_album": "Artist / Album / Title",
                 "artist_dash_album": "Artist - Album / 01 Title"}
MODE_OPTIONS = [("link", "Keep in place"), ("copy", "Copy and organise")]
PROGRESS_EVERY = 0.05          # seconds between progress signals from the worker


def size_text(n: int) -> str:
    gb = n / (1024 ** 3)
    if gb >= 1:
        return f"{gb:.1f} GB"
    mb = n / (1024 ** 2)
    return f"{mb:.1f} MB" if mb >= 1 else f"{max(1, round(n / 1024))} KB"


def _wrap(text: str, size: float = 13, weight: int = 500, color: str = "MUTE") -> QLabel:
    lab = QLabel(text)
    lab.setTextFormat(Qt.TextFormat.PlainText)     # never HTML (review S8)
    lab.setWordWrap(True)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {theme.PALETTES[theme.current_name()][color]}; background: transparent;")
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return lab


class _Bridge(QObject):
    progress = Signal(str, int, int, str)
    scanned = Signal(object)
    batch = Signal(object, object)
    finished = Signal(object, object)
    failed = Signal(str)


class _Throttle:
    """Progress from the worker at most every PROGRESS_EVERY seconds (and always the last one)."""

    def __init__(self, emit):
        self.emit, self.last = emit, 0.0

    def __call__(self, phase: str, done: int, total: int, name: str) -> None:
        now = time.monotonic()
        if now - self.last >= PROGRESS_EVERY or (total and done >= total) or phase == "done":
            self.last = now
            self.emit(phase, int(done), int(total), name)


class ImportPanel(_Panel):
    """`win`: the MainWindow (settings, the library snapshot, storing rows). `inputs`: folders / files;
    `itunes_xml`: an iTunes / Music library export instead."""

    closed = Signal()

    def __init__(self, win, inputs: list[str] = (), itunes_xml: str = "", start: bool = True, parent=None):
        super().__init__(640, parent)
        from .settings_panel import Row

        self._Row = Row
        self.win = win
        self.inputs = [str(p) for p in inputs]
        self.itunes_xml = str(itunes_xml or "")
        self.include_network = False      # iTunes songs on other computers: only after "Include them"
        s = win.settings
        self.opts = {
            "mode": "copy",                 # imported songs are always saved into the library folder
            "dest": s.get("import_dest") or str(paths.default_music_dir()),
            "layout": s.get("import_layout"),
            "duplicates": s.get("import_duplicates"),
            "fix": bool(s.get("import_fix_garbled")),
            "deck": bool(s.get("deck_register")),
            "remix_dir": single_remix.remix_dir(s),     # Settings › Library: single remixes -> Artist/Remix
            "known_albums": importer.album_counts(t for t in win.cache.tracks if t.own),
        }
        self.deck_db = Path(win.deck_db_path())
        self.step = "scanning"
        self.scan_res: importer.ScanResult | None = None
        self.run_res: importer.RunResult | None = None
        self.link: deck_link.LinkResult | None = None
        self.error = ""
        self.store_error = ""
        self.unsaved: list[str] = []                # copied into the library folder, but not saved (review A11)
        self.prog = ("finding", 0, 0, "")
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.bridge = _Bridge()
        self.bridge.progress.connect(self._on_progress)
        self.bridge.scanned.connect(self._on_scanned)
        self.bridge.batch.connect(self._on_batch)
        self.bridge.finished.connect(self._on_finished)
        self.bridge.failed.connect(self._on_failed)
        self.setAccessibleName(tr("Import"))
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(px(28), px(28), px(28), px(28))
        self.lay.setSpacing(px(18))
        self.buttons: dict[str, PillButton] = {}
        self.controls: dict = {}
        self.bar: ProgressBar | None = None
        self.count: Text | None = None
        self.current: Text | None = None
        self.heading: Heading | None = None
        self.rebuild()
        if start:
            self.start_scan()

    # ---- state ----------------------------------------------------------------------------------------------
    def busy(self) -> bool:
        return self.step in ("scanning", "running")

    def cancel(self) -> None:
        self._cancel.set()
        if self.count is not None:
            self.count.setText(tr("Cancelling…"))

    def wait(self, timeout: float = 30.0) -> None:
        """Tests: wait for the worker (its results still arrive through the event loop)."""
        if self._thread is not None:
            self._thread.join(timeout)

    def to_import(self) -> list[importer.Item]:
        if self.scan_res is None:
            return []
        return importer.chosen(self.scan_res, self.opts["duplicates"], self.opts["mode"])

    def set_option(self, key: str, value) -> None:
        """Review step: a choice changed (also remembered for the next import)."""
        self.opts[key] = value
        s = self.win.settings
        names = {"mode": "import_mode", "layout": "import_layout", "duplicates": "import_duplicates",
                 "fix": "import_fix_garbled"}
        if key in names:
            s.set(names[key], value)
        elif key == "dest":
            s.set("import_dest", "" if Path(value) == paths.default_music_dir() else str(value))
        s.save()
        if self.step == "review":
            self.rebuild()

    # ---- building -------------------------------------------------------------------------------------------
    def sizeHint(self):
        """The whole content's height (the options at their wrapped height, not the scroll area's guess);
        the overlay caps it at the window, and then the options scroll."""
        s = super().sizeHint()
        if getattr(self, "scroll", None) is None or getattr(self, "body", None) is None:
            return s
        bl = self.body.layout()
        w = max(1, self.width() - px(28) * 2 - px(6))
        want = bl.heightForWidth(w) if bl.hasHeightForWidth() else bl.sizeHint().height()
        return QSize(s.width(), s.height() - self.scroll.sizeHint().height() + want)

    def rebuild(self) -> None:
        from .export_panel import _clear

        _clear(self.lay)
        self.buttons, self.controls = {}, {}
        self.bar = self.count = self.current = None
        self.scroll = self.body = None
        getattr(self, "_" + self.step)()
        from PySide6.QtCore import QCoreApplication, QEvent

        QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall)
        self.layout().activate()
        self.updateGeometry()
        from .widgets import relayout_overlay

        relayout_overlay(self)

    def _head(self, l1: str, l2: str, warn: bool = False) -> None:
        self.heading = Heading(l1, l2, 26, 1.05, -0.02, color2="WARN" if warn else "SOFT")
        self.lay.addWidget(self.heading)

    def _foot(self, buttons: list[tuple[str, str, object]], text: str = "") -> None:
        row = QHBoxLayout()
        row.setSpacing(px(10))
        if text:
            row.addWidget(_wrap(text, 12), 1)
        else:
            row.addStretch(1)
        for name, kind, slot in buttons:
            if kind == "acc":
                b = PillButton(tr(name), 44, (26, 26), "ACC", "ACC_INK", hover="bright", size=14, weight=700)
            elif kind == "ink":
                b = PillButton(tr(name), 44, (26, 26), "INK", "PAPER", hover="bright", size=14, weight=700)
            else:
                b = PillButton(tr(name), 44, (20, 20), "RAISED", "INK", hover="WELL", size=14, weight=700)
            b.setAccessibleName(tr(name))
            b.clicked.connect(slot)
            row.addWidget(b)
            self.buttons[name] = b
        self.lay.addLayout(row)

    def _source_text(self) -> str:
        if self.itunes_xml:
            return breakable(self.itunes_xml)
        ins = self.inputs
        if not ins:
            return "—"
        shown = ins[:3]
        more = len(ins) - len(shown)
        return "\n".join(breakable(p) for p in shown) + ("\n" + tr("+ {n} more", n=f"{more:,}") if more > 0 else "")

    def _progress_widgets(self) -> None:
        self.bar = ProgressBar(10, "ACC")
        self.lay.addWidget(self.bar)
        self.count = Text("", 14, 700, "INK", tnum=True)
        self.lay.addWidget(self.count)
        self.current = Text("", 13, 500, "MUTE")
        self.lay.addWidget(self.current)
        self._on_progress(*self.prog)

    def _scanning(self) -> None:
        self._head(tr("Import"), tr("Reading files…") if not self.itunes_xml else tr("Reading the iTunes library…"))
        from .ffmpeg_panel import _InfoBox

        self.lay.addWidget(_InfoBox([("IMPORT FROM", self._source_text())]))
        self._progress_widgets()
        self._foot([("Cancel", "", self.cancel)], tr("You can keep listening while moum player looks at the files."))

    def _running(self) -> None:
        mode = self.opts["mode"]
        self._head(tr("Importing"), tr("Copying and organising") if mode == "copy" else tr("Adding to the library"))
        self._progress_widgets()
        self._foot([("Cancel", "", self.cancel)],
                   tr("You can keep listening while moum player imports. The original files are not changed."))

    def _review(self) -> None:
        from .ffmpeg_panel import _InfoBox

        r = self.scan_res
        todo = self.to_import()
        size = sum(it.tags.size for it in todo)
        self._head(tr("Import"), f"{trn('{n:,} song', '{n:,} songs', len(todo))} · {size_text(size)}")
        found = f"{trn('{n:,} song', '{n:,} songs', len(r.items))} · {size_text(r.total_size)}"
        items = [("IMPORT FROM", self._source_text()), ("FOUND", found)]
        left = self._left_out_text()
        if left:
            items.append(("NOT IMPORTED", left))
        self.lay.addWidget(_InfoBox(items))
        Row = self._Row
        # the options scroll when the window is too low for all of them (long Japanese hints)
        body = QWidget()
        body.setObjectName("importBody")
        body.setStyleSheet("#importBody { background: transparent; }")
        rows = QVBoxLayout(body)
        rows.setContentsMargins(0, 0, px(6), 0)
        rows.setSpacing(0)
        # the songs are saved into the library folder (named by their tags); the originals are not changed
        if self.opts["mode"] == "copy":
            example = self._example()
            change = PillButton(tr("Change…"), 38, (18, 18), "RAISED", "INK", hover="WELL", size=13, weight=700)
            change.setAccessibleName(tr("Change…"))
            change.clicked.connect(self._choose_dest)
            self.controls["Change…"] = change
            from .settings_panel import choice_pill

            lay = choice_pill("Folder layout", [(k, tr(v)) for k, v in LAYOUT_LABELS.items()], self.opts["layout"],
                              lambda v: self.set_option("layout", v), owner=self.win)
            self.controls["Folder layout"] = lay
            dest_row = Row(tr("Save to (library folder)"), tr("Songs are copied here, organised by artist and album. "
                                                          "The original files are not changed. {path}",
                                                          path=breakable(self.opts["dest"])), [change])
            dest_row.hint.setToolTip(plain_tip(self.opts["dest"]))
            rows.addWidget(dest_row)
            rows.addWidget(Row(tr("Folder layout"), tr("Songs are named like this: {path}", path=example), [lay]))
        n_dup = len(r.duplicates)
        if n_dup:
            dup = Segmented([("skip", tr("Skip")), ("import", tr("Import"))], self.opts["duplicates"], track="WELL", vpad=7)
            dup.setAccessibleName(tr("Duplicates"))
            dup.changed.connect(lambda v: self.set_option("duplicates", v))
            self.controls["Duplicates"] = dup
            rows.addWidget(Row(tr("Duplicates"), self._dup_text(), [dup]))
        garbled = r.garbled
        if garbled:
            it = garbled[0]
            shown, fixed = next(iter(it.fixes.values()))
            t = Toggle(self.opts["fix"], tr("Repair garbled tags"))
            t.toggled.connect(lambda on: self.set_option("fix", bool(on)))
            self.controls["Repair garbled tags"] = t
            rows.addWidget(Row(tr("Garbled tags"), trn(
                "{n} song has tags that look garbled (Japanese text read with the wrong encoding), e.g. “{shown}” → "
                "“{fixed}”. The repair is saved in moum player; the files are not changed.",
                "{n} songs have tags that look garbled (Japanese text read with the wrong encoding), e.g. “{shown}” → "
                "“{fixed}”. The repair is saved in moum player; the files are not changed.",
                len(garbled), shown=printable(shown), fixed=fixed), [t]))
        if r.itunes_network:
            inc = PillButton(tr("Include them"), 38, (18, 18), "RAISED", "INK", hover="WELL", size=13, weight=700)
            inc.setAccessibleName(tr("Include songs on other computers"))
            inc.clicked.connect(self.include_network_songs)
            self.controls["Include them"] = inc
            rows.addWidget(Row(tr("Songs on other computers"), trn(
                "{n:,} song of this library is on another computer in the network. moum player has not opened that "
                "location: opening it sends your Windows sign-in to that computer. Include it only if you know the "
                "computer.",
                "{n:,} songs of this library are on another computer in the network. moum player has not opened that "
                "location: opening it sends your Windows sign-in to that computer. Include them only if you know the "
                "computer.", r.itunes_network), [inc]))
        deck_ok = self.deck_db.is_file()
        if not deck_ok:
            self.opts["deck"] = False             # no deck database: nothing is written, nothing kept for later
        t = Toggle(self.opts["deck"] and deck_ok, tr("Add to moum deck"))
        if not deck_ok:
            t.setEnabled(False)
            t.setToolTip(tr("moum deck's database was not found, so nothing is added there."))
        else:
            t.toggled.connect(lambda on: self.opts.__setitem__("deck", bool(on)))
        self.controls["Add to moum deck"] = t
        rows.addWidget(Row(tr("Add to moum deck"), tr("Adds the folder to moum deck's library sources, so moum deck finds "
                                                  "these songs too. Nothing else in moum deck is changed."), [t]))
        self.body = body
        self.scroll = QScrollArea()
        self.scroll.setObjectName("bare")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        self.scroll.setWidget(body)
        self.scroll.setMinimumHeight(px(120))
        self.lay.addWidget(self.scroll, 1)
        n = len(todo)
        imp = trn("Import {n:,} song", "Import {n:,} songs", n)
        self._foot([("Cancel", "", self.closed), (imp, "acc", self.start_run)])
        self.import_btn = self.buttons[imp]
        self.import_btn.setEnabled(n > 0)

    def _example(self) -> str:
        todo = self.to_import() or (self.scan_res.items if self.scan_res else [])
        if not todo:
            return ""
        groups = importer._album_groups(todo, self.opts["fix"])
        for album, g in groups.items():               # same count as importer.run: songs already in the library
            g["count"] += (self.opts.get("known_albums") or {}).get(album, 0)
        rel = importer.relative_target(todo[0], self.opts["layout"], groups, self.opts["fix"], self.opts.get("remix_dir"))
        return rel.replace(os.sep, " / ")

    def _dup_text(self) -> str:
        r = self.scan_res
        a, b, c = r.count(importer.IN_LIBRARY), r.count(importer.IDENTICAL), r.count(importer.SAME_SONG)
        parts = []
        if a:
            parts.append(tr("{n} already in the library", n=f"{a:,}"))
        if b:
            parts.append(tr("{n} identical to a file in the library or in this import", n=f"{b:,}"))
        if c:
            parts.append(tr("{n} with the same title, artist, album and length", n=f"{c:,}"))
        return tr("Duplicates: {list}.", list="; ".join(parts))

    def _skipped_text(self) -> str:
        """Files left out because a folder above them is on the 'folder names not to read' list."""
        from ..library import skip_folders

        n = self.scan_res.skipped_folders if self.scan_res is not None else 0
        if n <= 0:
            return ""
        return trn("{n:,} song in folders not to read ({names}) was skipped.",
                   "{n:,} songs in folders not to read ({names}) were skipped.", n,
                   names=skip_folders.label(self.win.settings.get("skip_folder_names")))

    def _left_out_text(self, with_skipped: bool = True) -> str:
        r = self.scan_res
        parts = []
        if with_skipped and self._skipped_text():
            parts.append(self._skipped_text())
        if r.needs_ffmpeg:
            parts.append(tr("M4A files, because ffmpeg is not installed: {n}", n=f"{r.needs_ffmpeg:,}"))
        if r.skipped_types:
            kinds = ", ".join(f"{n:,} {ext.lstrip('.').upper()}" for ext, n in sorted(r.skipped_types.items()))
            parts.append(tr("{list} (file type not imported)", list=kinds))
        if r.unreadable:
            parts.append(tr("Files that could not be read: {n}", n=f"{len(r.unreadable):,}"))
        if r.itunes_missing:
            parts.append(tr("Songs of the iTunes library whose file is missing: {n}", n=f"{r.itunes_missing:,}"))
        if r.itunes_network:
            parts.append(tr("Songs of the iTunes library on another computer: {n}", n=f"{r.itunes_network:,}"))
        return "\n".join(parts)

    def _empty(self) -> None:
        from .ffmpeg_panel import _InfoBox

        skipped = self._skipped_text() if self.scan_res is not None else ""
        self._head(tr("Nothing to import"), skipped or tr("No music files found"))     # the reason, if we know it
        items = [("FROM", self._source_text())]
        if self.scan_res is not None:
            left = self._left_out_text(with_skipped=False)
            if left:
                items.append(("NOT IMPORTED", left))
        self.lay.addWidget(_InfoBox(items))
        self.lay.addWidget(_wrap(tr("moum player imports FLAC, MP3, WAV and AIFF files, and M4A when ffmpeg is "
                                    "installed. File types can be chosen in Settings › Library.")))
        self._foot([("Close", "ink", self.closed)])

    def _failed(self) -> None:
        self._head(tr("Import"), tr("Something went wrong"), warn=True)
        self.lay.addWidget(_wrap(tr("The import could not run: {why}", why=self.error), 14, 500, "INK"))
        self._foot([("Close", "", self.closed)])

    def _done(self) -> None:
        from .ffmpeg_panel import _InfoBox

        res = self.run_res
        n = max(0, len(res.added) - len(self.unsaved))     # songs not saved in the library are not "added"
        if res.cancelled:
            self._head(tr("Import cancelled"), trn("{n:,} song added", "{n:,} songs added", n))
        else:
            self._head(tr("Import finished"), trn("{n:,} song added", "{n:,} songs added", n))
        items = []
        if self.opts["mode"] == "copy" and self.unsaved:     # copied is not added: say both (review N2)
            items.append(("IMPORTED", tr("{n} songs added to the library ({copied} copied to {path})", n=f"{n:,}",
                                         copied=f"{len(res.added):,}", path=breakable(self.opts["dest"]))))
        elif self.opts["mode"] == "copy":
            items.append(("IMPORTED", tr("{n} songs copied to {path}", n=f"{n:,}", path=breakable(self.opts["dest"]))
                          + (" " + tr("({n} of them were already there)", n=f"{res.reused:,}") if res.reused else "")))
        else:
            items.append(("IMPORTED", tr("{n} songs, kept where they are", n=f"{n:,}")))
        if res.skipped:
            items.append(("SKIPPED", trn("{count} duplicate was not imported", "{count} duplicates were not imported", res.skipped, count=f"{res.skipped:,}")))
        if self._skipped_text():
            items.append(("NOT IMPORTED", self._skipped_text()))
        if res.fixes:
            items.append(("GARBLED TAGS", tr("{n} songs repaired in moum player", n=f"{len(res.fixes):,}")))
        if res.failed:
            p, why = res.failed[0]
            items.append(("FAILED", tr("{n} files could not be imported, e.g. {name} ({why})", n=f"{len(res.failed):,}",
                                       name=os.path.basename(p), why=why) + (" …" if len(res.failed) > 1 else "")))
        if self.store_error:
            items.append(("NOT SAVED", tr("The library could not be saved: {detail}", detail=self.store_error)))
        if self.unsaved:
            items.append(("NOT IN LIBRARY", trn(
                "{n} file was copied into {path} but is not in moum player's library, e.g. {name}. Import that "
                "folder again (Keep in place) to add it.",
                "{n} files were copied into {path} but are not in moum player's library, e.g. {name}. Import that "
                "folder again (Keep in place) to add them.", len(self.unsaved),
                path=breakable(self.opts["dest"]), name=os.path.basename(self.unsaved[0]))))
        items.append(("MOUM DECK", self.deck_text()))
        self.lay.addWidget(_InfoBox(items))
        self._foot([("Done", "ink", self.closed)])

    def deck_text(self) -> str:
        res, link = self.run_res, self.link
        if not res.added:
            return tr("Nothing to add.")
        if not self.opts["deck"]:
            return tr("Not added (turned off).")
        if link is None:
            return tr("moum player will add the folder when you open it next time.")
        if link.status == deck_link.ADDED:
            return tr("Added {path}. moum deck picks the songs up when it scans the folder.",
                      path=", ".join(breakable(p) for p in link.added))
        if link.status == deck_link.ALREADY:
            return tr("The folder is already in moum deck's library.")
        if link.status == deck_link.LOCKED:
            return tr("moum deck's database is busy. moum player will try again.")
        if link.status == deck_link.NO_DB:
            return tr("moum deck's database was not found, so nothing was added.")
        if link.status == deck_link.OLD_SCHEMA:
            return tr("This moum deck cannot take folders from moum player (it is too old). Add the folder in "
                      "moum deck.")
        return tr("Could not be added: {detail}", detail=link.detail)

    # ---- the work -------------------------------------------------------------------------------------------
    def start_scan(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._cancel.clear()
        self.step = "scanning"
        self.prog = ("finding", 0, 0, "")
        self.rebuild()
        b = self.bridge
        entries = self.win.import_index_entries()
        types = list(self.win.settings.get("import_types"))
        ffmpeg = self.win.ffmpeg_available()
        inputs, xml, network = list(self.inputs), self.itunes_xml, self.include_network
        prog = _Throttle(b.progress.emit)

        def work():
            try:
                index = importer.LibraryIndex(entries)
                itunes = parse_itunes_library(xml, include_network=network) if xml else None
                res = importer.scan(inputs, types, ffmpeg, index, progress=prog, cancel=self._cancel.is_set,
                                    itunes=itunes, itunes_xml=xml)
            except ITunesLibraryError as exc:
                b.failed.emit(str(exc))
            except Exception as exc:  # noqa: BLE001 - any surprise ends in the failed step, not a crash
                b.failed.emit(f"unexpected error: {exc}")
            else:
                b.scanned.emit(res)

        self._thread = threading.Thread(target=work, name="import-scan", daemon=True)
        self._thread.start()

    def include_network_songs(self) -> None:
        """The person chose to include the iTunes songs on other computers: read the library again."""
        if self.include_network or self._thread is not None and self._thread.is_alive():
            return
        self.include_network = True
        self.start_scan()

    def start_run(self) -> None:
        if self._thread is not None and self._thread.is_alive() or self.scan_res is None:
            return
        if not self.to_import():
            return
        if self.opts["mode"] == "copy":
            try:
                os.makedirs(self.opts["dest"], exist_ok=True)
            except OSError as exc:
                self.win.show_toast(tr("The music folder cannot be used: {detail}", detail=exc.strerror or str(exc)))
                return
        self._cancel.clear()
        self.step = "running"
        self.prog = ("adding", 0, len(self.to_import()), "")
        self.rebuild()
        b = self.bridge
        o = dict(self.opts)
        scan_res, deck_db = self.scan_res, self.deck_db
        prog = _Throttle(b.progress.emit)

        def work():
            link = None
            try:
                res = importer.run(scan_res, o["mode"], o["dest"], o["layout"], o["duplicates"], o["fix"],
                                   on_rows=lambda rows, fx: b.batch.emit(rows, fx), progress=prog,
                                   cancel=self._cancel.is_set, remix_dir=o.get("remix_dir"), known_albums=o.get("known_albums"))
                if o["deck"] and res.folders and not res.cancelled:
                    b.progress.emit("deck", 0, 0, "")
                    link = deck_link.register_folders(deck_db, res.folders)
            except Exception as exc:  # noqa: BLE001
                b.failed.emit(f"unexpected error: {exc}")
                return
            b.finished.emit(res, link)

        self._thread = threading.Thread(target=work, name="import-run", daemon=True)
        self._thread.start()

    # ---- results (UI thread) -----------------------------------------------------------------------------------
    def _on_progress(self, phase: str, done: int, total: int, name: str) -> None:
        self.prog = (phase, done, total, name)
        if self.bar is not None:
            self.bar.set_frac(done / total if total else 0.0)
        if self.count is not None and not self._cancel.is_set():
            if phase == "finding":
                txt = trn("{count} music file found", "{count} music files found", done, count=f"{done:,}") if done else ""
            elif phase == "reading":
                txt = tr("Reading tags · {done} of {total}", done=f"{done:,}", total=f"{total:,}")
            elif phase == "deck":
                txt = tr("Adding the folder to moum deck…")
            elif phase == "copying":
                txt = tr("Copying · {done} of {total}", done=f"{done:,}", total=f"{total:,}")
            elif phase == "adding":
                txt = tr("Adding · {done} of {total}", done=f"{done:,}", total=f"{total:,}")
            else:
                txt = ""
            self.count.setText(txt)
        if self.current is not None:
            self.current.setText(name)

    def _on_scanned(self, res) -> None:
        self.scan_res = res
        if res.cancelled:
            self.step = "cancelled"                   # not busy any more, so the overlay can close
            self.closed.emit()
            return
        self.step = "review" if res.items else "empty"
        self.rebuild()
        b = self.buttons.get(next((k for k in self.buttons if k.startswith("Import ")), ""), None)
        if b is not None and b.isEnabled():
            b.setFocus()

    def _on_batch(self, rows, fixes) -> None:
        if not self.store_error:
            try:
                self.win.store_import_rows(rows, fixes)
                return
            except Exception as exc:  # noqa: BLE001 - PlayerDBError: stop, say so
                self.store_error = str(exc)
                self._cancel.set()
        # not saved: the files copied for these rows are listed on the done screen, not forgotten (review A11)
        copied = [r.path for r in rows if getattr(r, "mode", "") == "copy"]
        if copied:
            self.unsaved += copied
            logger.warning("import: copied but not saved in player.db: %s", copied)

    def _on_finished(self, res, link) -> None:
        self.run_res, self.link = res, link
        self.step = "done"
        self.win.import_finished(self, res, link)
        self.rebuild()
        if "Done" in self.buttons:
            self.buttons["Done"].setFocus()

    def _on_failed(self, why: str) -> None:
        self.error = why
        self.step = "failed"
        self.rebuild()

    def _choose_dest(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        d = QFileDialog.getExistingDirectory(self.win, tr("Copy to"), self.opts["dest"])
        if d:
            self.set_option("dest", d)
