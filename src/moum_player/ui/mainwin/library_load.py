"""MainWindow: library."""
from __future__ import annotations

import dataclasses
import datetime
import logging
import os
from pathlib import Path

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QFileDialog

from ... import paths, startup_log
from ...library import models as lm
from ...library import overrides
from ...library.deck_reader import DeckChangeWatcher, read_library
from ...library import purchase_sources as psrc
from ...library.player_db import LibRow, path_key
from ..i18n import tr, trn
from ..theme import px
from ..widgets import PopupMenu, add_action

from .common import OWN_ID_BASE

logger = logging.getLogger(__name__)


ALBUM_SORT_KEYS = ("new", "old", "az", "artist", "year", "year_old")


class LibraryMixin:
    # ==== library ===============================================================================================
    def deck_db_path(self) -> Path:
        if self._deck_db is not None:
            return self._deck_db
        custom = self.settings.get("deck_db_path")
        return Path(custom) if custom else paths.default_deck_db_path()

    def _deck_writer_busy(self) -> bool:
        """The relink or the hand-over of queued changes (review PC-1) is writing moum deck's database."""
        return any(getattr(getattr(self, name, None), "running", False) for name in ("deck_relink", "deck_outbox"))

    def load_library(self, force: bool = False, background: bool = False) -> None:
        """Read moum deck's library and show it. `background` (the periodic refresh after deck changed): the
        read runs on a worker thread and the result is applied here when it is done (review A9: a large
        library froze the window every time moum deck wrote)."""
        if self._shutdown_done or self._closing:
            return                                   # a late timer / job signal must not reopen moum deck's DB
        if self._deck_writer_busy():
            return                                   # moum deck's DB is being written: do not hold a connection to it
        path = self.deck_db_path()
        w = self._deck_watch
        if w is None or w.path != path:
            if w is not None:
                w.close()
            w = self._deck_watch = DeckChangeWatcher(path)
        if not force and not self._lib_stale and self.cache.status == lm.OK and not w.poll():
            return
        if self._lib_reading is not None:
            if background:
                return                           # a read is under way: its result is about to be shown
            self._lib_reading = None             # a forced read now: the running one's result is dropped
        w.arm()                                  # baseline before the read (see DeckChangeWatcher)
        if background:
            from ...library import skip_folders

            skip = () if self._skip_off else skip_folders.current()
            token = object()
            self._lib_reading = token

            def done(data):
                if self._lib_reading is not token:
                    return                       # a forced read came meanwhile (or the window is closing)
                self._lib_reading = None
                if isinstance(data, Exception) or path != self.deck_db_path() or self._deck_writer_busy():
                    self._lib_stale = True       # tried again on the next tick (a relink reloads by itself)
                    return
                self._show_library(data, w)

            self.run_job(lambda _rep, _cancelled: read_library(path, skip_names=skip), done)
            return
        data = read_library(path, skip_names=()) if self._skip_off else read_library(path)
        self._show_library(data, w)

    def _show_library(self, data, w) -> None:
        startup_log.mark("deck_db_read")
        self._last_read = datetime.datetime.now()
        # splash "Checking N files" (D11): the player's own values applied + the library cache built
        self._step(tr("Checking {n} files", n=f"{len(data.tracks):,}"), 0.55, data.status)
        self._lib_stale = data.status != lm.OK   # retry on the next poll
        if data.status != lm.OK:
            w.close()                            # do not hold a file we cannot read
        self._db_state, self._db_detail = data.status, data.message
        if data.status != lm.OK and self._deck_raw:
            self._show_db_state()                # keep what is shown; just say the refresh failed
            return
        self._deck_raw = list(data.tracks)
        self._deck_playlists = list(data.playlists)
        self._marks = None                       # cue points may have changed in moum deck too
        self._apply_library()
        self._step(tr("Loading artwork"), 0.8)
        self._show_db_state()
        self._refresh_sidebar()
        self._resend_playlists_if_deck_changed(len(self._deck_raw))
        self.refresh()
        self._refresh_queue()
        self._update_now_playing()
        # a file in both moum deck's database and player.db is one song: count unique normalised paths
        self._notify_skipped(len({path_key(p) for p in data.hidden_paths} | self._own_hidden_keys))

    # ---- songs inside a skipped folder ("_original"): hidden, never deleted --------------------------------
    def _load_own_rows(self) -> list[LibRow]:
        """player.db `library` without the songs inside a skipped folder (they stay in the database, so
        nothing is lost if the setting changes). Counted in `_own_hidden`."""
        from ...library import skip_folders

        rows = self.pdb.library_rows()
        if self._skip_off:
            self._own_hidden = 0
            return rows
        keep = skip_folders.keep(rows, lambda r: r.path)
        self._own_hidden = len(rows) - len(keep)
        kept = {id(r) for r in keep}
        self._own_hidden_keys = {path_key(r.path) for r in rows if id(r) not in kept}
        return keep

    def _notify_skipped(self, n: int) -> None:
        """One-time (per count) toast: N songs left out because they sit in a skipped folder. The files stay;
        Undo shows them again until the app is restarted."""
        if n <= 0 or self._skip_off or self.settings.get("skip_hidden_notified") == n:
            return
        self.settings.set("skip_hidden_notified", n)
        self.settings.save()
        from ...library import skip_folders

        names = skip_folders.label(self.settings.get("skip_folder_names"))
        self.show_toast(trn("Left out of the library: {n} song in folders not to read ({names})",
                            "Left out of the library: {n} songs in folders not to read ({names})", n, names=names),
                        12000, actions=[("Undo", self.undo_skipped, True)], dot="ACC", kind="skipped")

    def undo_skipped(self) -> None:
        self._skip_off = True
        self._own_changed_all()
        self.show_toast(tr("Showing them again until moum player is restarted."), 6000, dot="ACC")

    def _own_changed_all(self) -> None:
        """Own rows + deck's read again (the skip list or its Undo changed)."""
        self._own_rows = self._load_own_rows()
        self._own_tracks = None
        self.load_library(force=True)

    # ---- the player's own songs (P2) + deck's songs = the library shown ------------------------------------
    def own_tracks(self) -> list[lm.Track]:
        """Track objects for the player's own songs (player.db `library`), built once per change."""
        if self._own_tracks is None:
            self._own_tracks = [lm.Track(
                id=OWN_ID_BASE + int(r.id), path=r.path, title=r.title, artist=r.artist, album=r.album, genre=r.genre,
                year=r.year, duration=r.duration, added_at=r.added_at, file_format=r.file_format,
                track_number=r.track_number, disc_number=r.disc_number, own=True, tag_album_artist=r.album_artist,
                album_artist=r.album_artist, missing=r.missing, bpm=r.bpm, key=r.musical_key,
                bpm_prov=r.bpm is not None, key_prov=bool(r.musical_key), label=r.label, tag_label=r.label,
                catalog_no=r.catalog_no, tag_catalog_no=r.catalog_no, composer=r.composer, tag_composer=r.composer,
                comment=r.comment, tag_comment=r.comment)
                for r in self._own_rows if r.id is not None]
        return self._own_tracks

    def _deck_with_moves(self) -> list[lm.Track]:
        """deck's songs; those whose file the player moved / converted (player.db `moves`, not yet relinked in
        moum deck's library) are shown at their new path, so edits and play counts - which moved with them -
        keep applying."""
        deck = self._deck_raw
        try:
            moves = self.pdb.pending_moves() if deck else []
        except Exception:  # noqa: BLE001
            moves = []
        if not moves:
            return deck
        new_of = {path_key(a): b for a, b in moves}
        out = []
        for t in deck:
            b = new_of.get(path_key(t.path))
            if b is not None:
                t = dataclasses.replace(t, path=b, file_format=os.path.splitext(b)[1].lstrip(".").lower())
            out.append(t)
        return out

    def _merged_tracks(self) -> list[lm.Track]:
        """deck's songs + the player's own, one row per file (normalised path): a file moum deck also
        has shows deck's row (with BPM / key) - where deck has not analysed it yet, the player's
        provisional BPM / key fill in. Only deck songs whose file name matches one of the player's
        are normalised, so a big deck library costs next to nothing."""
        own = self.own_tracks()
        deck = self._deck_with_moves()
        if not own:
            return list(deck)
        names = {os.path.basename(t.path).casefold() for t in own}
        own_by_key = {path_key(t.path): t for t in own}
        out, deck_keys = [], set()
        for t in deck:
            if t.path.replace("\\", "/").rsplit("/", 1)[-1].casefold() in names:
                k = path_key(t.path)
                deck_keys.add(k)
                o = own_by_key.get(k)
                if o is not None and ((not t.bpm and o.bpm) or (not t.key and o.key)
                                      or o.tag_label or o.tag_catalog_no or o.tag_composer or o.tag_comment):
                    t = dataclasses.replace(t)
                    if not t.bpm and o.bpm:
                        t.bpm, t.bpm_prov = o.bpm, True
                    if not t.key and o.key:
                        t.key, t.key_prov = o.key, True
                    # the file's label / catalog number tags (an older deck has no such columns; a newer deck's
                    # own value stays where the file tag is empty)
                    t.tag_label = t.label = o.tag_label or t.tag_label
                    t.tag_catalog_no = t.catalog_no = o.tag_catalog_no or t.tag_catalog_no
                    # the composer / comment the player read from the file (U-9) win over deck's where they are set
                    t.tag_composer = t.composer = o.tag_composer or t.tag_composer
                    t.tag_comment = t.comment = o.tag_comment or t.tag_comment
            out.append(t)
        return out + [t for t in own if path_key(t.path) not in deck_keys]

    def _apply_library(self) -> None:
        """Rebuild the shown library from deck's last read + the player's own songs + the overrides."""
        merged = self._merged_tracks()
        self._deck_tracks = merged
        self._keys = {}
        startup_log.mark("tracks_merged")
        visible, removed = overrides.apply(merged, self._ov, self._art_files)
        self._apply_song_stats(visible)
        startup_log.mark("overrides_applied")
        self._removed_ids = {t.id for t in removed}
        self.cache.load(lm.LibraryData(status=self._db_state, message=self._db_detail, tracks=visible,
                                       playlists=self._deck_playlists, db_path=str(self.deck_db_path())))
        startup_log.mark("cache_built")
        startup_log.info(tracks=len(visible), deck_songs=len(self._deck_raw), own_songs=len(self._own_rows),
                         overrides=len(self._ov), playlists=len(self._deck_playlists),
                         deck_db_found=self._db_state != lm.MISSING, deck_db_status=self._db_state)

    def _own_changed(self) -> None:
        """player.db `library` changed (import, rescan, folder removed): show it."""
        self._own_rows = self._load_own_rows()
        self._own_tracks = None
        self._apply_library()
        self._refresh_sidebar()
        self.refresh()
        self._refresh_queue()
        self._update_now_playing()

    def _show_db_state(self) -> None:
        st = self._db_state
        if st == lm.OK:
            self.sidebar.db.set_state(tr("moum deck · connected"), "ACC", tr("BPM and Key come from moum deck. Read-only."))
            self.banner.hide()
        elif st == lm.LOCKED:
            self.sidebar.db.set_state(tr("moum deck · in use"), "LOCKED", tr("In use by moum deck. Showing last values."))
            self.banner.set_content(tr("moum deck is using its database right now. "
                                       "BPM and Key will refresh when it is free."), "LOCKED", tr("Retry"))
            self.banner.show()
        elif st == lm.MISSING:
            self.sidebar.db.set_state(tr("moum deck · not found"), "WARN", tr("Not found. Provisional BPM and key shown."))
            self.banner.set_content(tr("moum deck database not found. BPM and key shown fainter are moum player's "
                                       "provisional values until moum deck has analysed your library."), "WARN", tr("Locate…"))
            self.banner.show()
        else:
            self.sidebar.db.set_state(tr("moum deck · cannot read"), "WARN",
                                      tr("The moum deck database could not be read: {detail}", detail=self._db_detail))
            self.banner.set_content(tr("The moum deck database could not be read: {detail}", detail=self._db_detail),
                                    "WARN", tr("Locate…"))
            self.banner.show()
        dim = st == lm.MISSING
        for v in (self.songs_pane, self.album_pane):
            if v.tmodel.dim != dim:
                v.tmodel.dim = dim
                v.viewport().update()

    def _banner_action(self) -> None:
        if self._db_state == lm.LOCKED:
            self.load_library(force=True)
        else:
            self.choose_library_file()

    def choose_library_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("moum deck library"), str(paths.deck_app_data_dir()),
                                              "SQLite (*.db);;" + tr("All files") + " (*)")
        if path:
            self._deck_db = None
            self.settings.set("deck_db_path", path)
            self.settings.save()
            self.load_library(force=True)

    def playlists(self) -> list[lm.Playlist]:
        """deck's playlists in the order they were made (playlists.id), as the mock-up lists them;
        the deck reader itself keeps returning them by name."""
        return sorted(self.cache.playlists, key=lambda p: p.id)

    def album_sort(self) -> str:
        o = self.settings.get("album_sort")
        return o if o in ALBUM_SORT_KEYS else "new"

    def albums(self) -> list[lm.AlbumInfo]:
        """Albums in the order picked on the Albums page: by the date the album was added (its first
        song's added date; songs without one count by their library order) - newest or oldest first -
        or by name (the cache's natural order)."""
        albums = self.cache.albums()
        order = self.album_sort()
        if order == "az":
            return list(albums)
        if order == "artist":                               # A-Z by the artist shown on the card, then the name
            return sorted(albums, key=lambda a: (a.artist == "", a.artist.casefold(), a.name.casefold()))
        if order in ("year", "year_old"):                   # songs with no year last, either way
            have = sorted((a for a in albums if a.year), key=lambda a: (a.year, a.name.casefold()),
                          reverse=order == "year")
            return have + [a for a in albums if not a.year]

        def added(a: lm.AlbumInfo):
            dates = [t.added_at for t in a.tracks if t.added_at]
            return (min(dates) if dates else "", min((t.id for t in a.tracks), default=0))
        return sorted(albums, key=added, reverse=order == "new")

    def _album_sort_menu(self) -> None:
        from ..library_page import ALBUM_SORTS
        m = PopupMenu("checks", self, width=220)
        cur = self.album_sort()
        for k, label in ALBUM_SORTS.items():
            a = add_action(m, tr(label), checkable=True, checked=k == cur)
            a.triggered.connect(lambda _on=False, k=k: self.set_album_sort(k))
        btn = self.page.album_sort_btn
        g = btn.mapToGlobal(QPoint(btn.width(), btn.height() + px(8)))
        m.adjustSize()
        m.popup_at(QPoint(g.x() - px(220), g.y()))
        self._open_popup = m

    def set_album_sort(self, order: str) -> None:
        if order in ALBUM_SORT_KEYS and order != self.album_sort():
            self.settings.set("album_sort", order)
            self.refresh()

    def source_counts(self) -> dict[str, int]:
        counts = {s.key: 0 for s in psrc.all_sources()}
        for t in self.cache.tracks:
            if t.source:
                counts[t.source] = counts.get(t.source, 0) + 1
        return counts

    def _apply_artist_grouping(self) -> bool:
        """Settings > Library > Group artists by / Artist name exceptions -> the cache (display only)."""
        s = self.settings
        return self.cache.set_artist_grouping(s.get("artist_grouping"), s.get("artist_dont_split"),
                                              s.get("artist_also_split"))

    def _refresh_sidebar(self) -> None:
        c = self.cache
        self._rebuild_player_playlists()
        self.sidebar.set_counts({"songs": len(c.tracks), "albums": c.album_count(), "artists": c.artist_count(),
                                 "playlists": len(c.playlists) + len(self._ppl)})
        self.sidebar.set_playlists([(p.id, p.name, len(c.playlist_tracks(p))) for p in self.playlists()],
                                   [(pid, name, len(ts)) for pid, name, ts in self.player_playlists()])
        self.sidebar.set_sources_visible(bool(c.tracks))
        self.sidebar.set_playlists_visible(bool(self.settings.get("show_deck_playlists")))
        if self.sidebar.src_sig != self.sidebar.source_signature(psrc.visible_sources()):
            self.sidebar.set_sources(psrc.visible_sources())
        self.sidebar.set_show_empty_sources(bool(self.settings.get("sources_show_empty")))
        self.sidebar.set_source_counts(self.source_counts())
        self._show_db_state()
        self._select_sidebar()

    def _select_sidebar(self) -> None:
        f = self.filter
        pl = f[1] if f and f[0] == "pl" else None
        src = f[1] if f and f[0] == "src" else None
        own = f[1] if f and f[0] == "pp" else None
        self.sidebar.select(self.view, pl, src, own)
