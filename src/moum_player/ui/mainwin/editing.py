"""MainWindow: moum player library: Edit properties, Remove from library (player.db)."""
from __future__ import annotations

import logging
import os
from functools import partial
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QFileDialog

from ...library import models as lm
from ...library import overrides
from ...library.cache import album_key
from ...library.player_db import Override, PlayerDBError, path_key
from ..edit_dialog import PURCHASE_KEYS, EditPanel
from ..i18n import tr, trn
from ..widgets import Overlay

from .common import plural

logger = logging.getLogger(__name__)


class EditingMixin:
    # ==== songs whose edits are not in their files yet (E4) ==========================================================
    TAGS_PENDING_KEY = "tags_pending"

    @property
    def tags_pending(self) -> set[str]:
        """Path keys of songs whose tags are not in their files yet: edited while another task was running, or a
        downloaded cover that moum player was closing before it could put into the file (review W5).
        Edit › Write tags to files… lists them first. Kept in player.db, so the list outlives a restart."""
        return self._tags_pending

    @tags_pending.setter
    def tags_pending(self, keys: set[str]) -> None:
        keys = set(keys)
        if keys != getattr(self, "_tags_pending_saved", None):
            import json

            if self.pdb.set_session({self.TAGS_PENDING_KEY: json.dumps(sorted(keys), ensure_ascii=False)}):
                self._tags_pending_saved = set(keys)     # not saved: the next change tries again (review LL2)
        self._tags_pending = keys

    def mark_tags_pending(self, keys) -> None:
        """Adds marks. A check of Edit › Write tags to files… that is running keeps them, also a mark that was
        already there: the song was edited again after the check looked at it (review LL-a)."""
        keys = set(keys)
        if not keys:
            return
        self.tags_pending = self.tags_pending | keys
        if getattr(self, "_tags_marked_since", None) is not None:
            self._tags_marked_since |= keys

    def _load_tags_pending(self) -> set[str]:
        import json

        import sqlite3

        try:
            keys = json.loads(self.pdb.session(self.TAGS_PENDING_KEY) or "[]")
        except (ValueError, TypeError, sqlite3.Error):
            keys = []
        keys = {k for k in keys if isinstance(k, str) and k} if isinstance(keys, list) else set()
        self._tags_pending_saved = set(keys)
        return keys

    # ==== moum player library: Edit properties, Remove from library (player.db) =======================================
    def _selected_tracks(self) -> list[lm.Track]:
        p = self.page.page() if getattr(self, "page", None) else ""
        if p == "songs":
            return self.songs_pane.selected_tracks()
        if p == "album":
            return self.album_pane.selected_tracks()
        return []

    def _edit_target(self) -> tuple | None:
        """("track", Track) for one selected song; ("multi", [Track]) for several (P2: edited together);
        ("album", key) on an album page with nothing selected; else None."""
        ts = self._selected_tracks()
        if len(ts) == 1:
            return "track", ts[0]
        if len(ts) > 1:
            return "multi", ts
        f = self.filter
        if not ts and f and f[0] == "album" and self.page.page() == "album":
            return "album", f[1]
        return None

    def edit_properties(self) -> None:
        tgt = self._edit_target()
        if tgt is None:
            return
        kind, val = tgt
        if kind == "track":
            self.edit_track(val)
        elif kind == "multi":
            self.edit_multi(val)
        else:
            self.edit_album(val)

    def _key(self, t: lm.Track) -> str:
        k = self._keys.get(t.id)
        if k is None:
            k = self._keys[t.id] = path_key(t.path)
        return k

    def _deck_text(self, t: lm.Track) -> str:
        """BPM · KEY in Edit properties: moum deck's analysis, or the player's provisional values (said so)."""
        deck_ok = self._db_state != lm.MISSING
        bpm = t.bpm if t.bpm and (t.bpm_prov or deck_ok) else None
        key = t.key if t.key and (t.key_prov or deck_ok) else ""
        if not bpm and not key:
            return "—"
        text = " · ".join(x for x in (f"{bpm:.0f} BPM" if bpm else "", key) if x)
        return text + (" " + tr("(provisional)") if (bpm and t.bpm_prov) or (key and t.key_prov) else "")

    def _read_only_reason(self) -> str:
        if self.pdb.update_held:
            return tr("The moum player library could not be updated to the new format (not enough free space). "
                      "Changes cannot be saved this time.")
        if self.pdb.read_only:
            return tr("The moum player library was saved by a newer moum player. Changes cannot be saved.")
        return ""

    def edit_track(self, t: lm.Track) -> None:
        values = {"title": t.title, "artist": t.artist, "album_artist": t.album_artist or t.artist, "album": t.album,
                  "genre": t.genre, "track_no": t.track_number, "year": t.year, "source": t.source or None,
                  "composer": t.composer, "comment": t.comment, "rating": int(t.rating or 0)}
        values["disc_no"], values["disc_total"] = self._disc_values([t])[0]
        from ...library import mojibake

        garbled = {k: s for k, (_v, s) in mojibake.check(values).items()}
        values.update(self._purchase_values([t])[0])
        panel = EditPanel("track", mojibake.printable(t.display_title), values, str(Path(t.path)), self._deck_text(t),
                          t.album or t.display_title, self.cache.art_path(t), read_only_reason=self._read_only_reason(),
                          garbled=garbled)
        panel.fields["title"].setPlaceholderText(t.display_title)
        self._show_edit("track", [t], panel)

    @staticmethod
    def _disc_values(ts: list[lm.Track]) -> list[tuple]:
        """[(disc number, number of discs)] of each song as the Edit dialog shows it: the player's own values, and
        for the total the file's tag when the player has none (read on demand; skipped for a very large selection)."""
        from ...library import tag_writer as tw

        out = []
        for t in ts:
            total = t.disc_total or None
            if total is None and len(ts) <= 50 and tw.can_write(t.path):
                try:
                    total = tw.read_values(t.path).get("disc_total") or None
                except Exception:                                   # noqa: BLE001 - unreadable file: no total
                    total = None
            out.append((t.disc_number or None, total))
        return out

    @staticmethod
    def _purchase_values(ts: list[lm.Track]) -> tuple[dict, set]:
        """Label / Catalog # / Purchased / Price (+ currency) of the songs for the edit dialog: the shared
        value, or None and listed in `mixed` where they differ."""
        cur = {"label": [t.label for t in ts], "catalog_no": [t.catalog_no for t in ts],
               "purchase_date": [t.purchase_date for t in ts],
               "price": [overrides.format_price(t.price, t.currency) for t in ts],
               "currency": [t.currency or "JPY" for t in ts]}
        values, mixed = {}, set()
        for k, vs in cur.items():
            if len(set(vs)) == 1:
                values[k] = vs[0]
            else:
                values[k] = None
                mixed.add(k)
        return values, mixed

    def edit_multi(self, tracks: list[lm.Track]) -> None:
        """Edit properties with several songs selected (P2): Artist / Album artist / Album / Genre / Year /
        Source for all of them; a field the songs differ in shows "Mixed" and is left alone unless typed in.
        Change artwork… sets one cover for all of them."""
        ts = list(tracks)
        if len(ts) < 2:
            if ts:
                self.edit_track(ts[0])
            return
        cur = {"artist": [t.artist for t in ts], "album_artist": [t.album_artist or t.artist for t in ts],
               "album": [t.album for t in ts], "genre": [t.genre for t in ts], "year": [t.year for t in ts],
               "source": [t.source or None for t in ts], "composer": [t.composer for t in ts],
               "comment": [t.comment for t in ts], "rating": [int(t.rating or 0) for t in ts]}
        discs = self._disc_values(ts)
        cur["disc_no"], cur["disc_total"] = [d[0] for d in discs], [d[1] for d in discs]
        values, mixed = {}, set()
        for k, vs in cur.items():
            if len(set(vs)) == 1:
                values[k] = vs[0]
            else:
                values[k] = None
                mixed.add(k)
        pv, pm = self._purchase_values(ts)
        values.update(pv)
        mixed |= pm
        folders = {str(Path(t.path).parent) for t in ts}
        try:
            folder = folders.pop() if len(folders) == 1 else os.path.commonpath(list(folders))
        except ValueError:                              # different drives
            folder = ""
        file_text = plural(len(ts), "file") + (f" · {folder}" if folder else "")
        panel = EditPanel("multi", plural(len(ts), "song"), values, file_text, art_name=values.get("album") or ts[0].album or ts[0].display_title,
                          art_path=self.cache.art_path(ts[0]), can_remove_art=any(t.art_file for t in ts),
                          read_only_reason=self._read_only_reason(), mixed=mixed)
        panel.change_artwork.connect(self._pick_artwork)
        panel.remove_artwork.connect(self._drop_artwork)
        self._show_edit("multi", ts, panel)

    # ---- garbled tags (P2) -------------------------------------------------------------------------------------
    def garbled_in(self, tracks) -> list[tuple]:
        """[(track, {field: (shown, suggested)})] for the songs whose text looks garbled."""
        from ...library import mojibake

        out = []
        for t in tracks:
            vals = {"title": t.title, "artist": t.artist, "album": t.album, "album_artist": t.album_artist,
                    "genre": t.genre}
            fx = mojibake.check(vals)
            if fx:
                out.append((t, fx))
        return out

    # ---- 整理・掃除: Merge artist names / Organise files (ui/tidy.py) -------------------------------------------------
    def open_merge_artists(self):
        from .. import tidy

        return tidy.open_merge_artists(self)

    def open_organise(self):
        from .. import tidy

        return tidy.open_organise(self)

    def open_tidy_remixes(self):
        from .. import tidy

        return tidy.open_tidy_remixes(self)

    def open_write_tags(self):
        """Edit › Write tags to files… (ui/write_tags_panel.py)."""
        from ..write_tags_panel import open_write_tags

        return open_write_tags(self)

    def open_undo_tags(self):
        """Edit › Undo tag writes… (ui/write_tags_panel.py)."""
        from ..write_tags_panel import open_undo_tags

        return open_undo_tags(self)

    def open_duplicates(self, tracks=None):
        """Edit › Find duplicates… (ui/dupes_relink.py)."""
        from ..dupes_relink import open_duplicates

        return open_duplicates(self, tracks)

    def open_relink(self):
        """Edit › Find missing files… (ui/dupes_relink.py)."""
        from ..dupes_relink import open_relink

        return open_relink(self)

    def open_find_covers(self, keys=None):
        """Edit › Find missing covers… / the album menu's Find cover online… (ui/online_tools.py)."""
        from ..online_tools import open_find_covers

        return open_find_covers(self, keys)

    def open_complete_tags(self, tracks=None):
        """Edit › Complete missing tags… / the song menu (ui/online_tools.py)."""
        from ..online_tools import open_complete_tags

        return open_complete_tags(self, tracks)

    def selected_album_keys(self, tracks=None) -> list[str]:
        """The albums of the selected songs (or of `tracks`): what "Look up album info" works on."""
        from ..online_tools import album_keys_of

        return album_keys_of(self, tracks if tracks is not None else self._selected_tracks())

    def open_album_lookup(self, keys=None):
        """Edit › Look up info of ... albums online… / the album and song menus / Settings › Online: compare an album
        with MusicBrainz and take over what you tick (ui/online_tools.py, ui/album_lookup_panel.py)."""
        from ..online_tools import open_album_lookup

        return open_album_lookup(self, keys)

    def open_fix_garbled(self, tracks=None):
        """The song menu's / Settings › Library's "Fix garbled tags…": the suggested repairs, each with a
        tick; Fix stores the ticked ones in the moum player library (the files are not changed)."""
        from ..bg_job import leave, make_room
        from ..fix_panel import FixGarbledPanel

        ok, back_to = make_room(self)
        if not ok:
            return None
        found =self.garbled_in(tracks if tracks is not None else self.cache.tracks)
        if not found:
            self.show_toast(tr("No garbled tags were found."), 5000, dot="ACC")
            if back_to:
                self.open_settings(back_to)
            return None
        panel = FixGarbledPanel(found, read_only_reason=self._read_only_reason())

        closed = partial(leave, self, back_to)

        panel.closed.connect(closed)
        panel.apply_requested.connect(lambda picks: (self.apply_garbled_fixes(picks), closed()))
        self._open_overlay(panel, tr("Fix garbled tags"))
        panel.fix_btn.setFocus()
        return panel

    def _store_overrides(self, rows: list[Override]) -> None:
        """player.db first, then the copy in memory (an empty override means no row). The one way overrides are
        stored (review A23). Raises PlayerDBError."""
        self.pdb.save_overrides(rows)
        for o in rows:
            k = path_key(o.path)
            if o.is_empty():
                self._ov.pop(k, None)
            else:
                self._ov[k] = o

    def save_overrides(self, rows: list[Override], tracks=None) -> bool:
        """`_store_overrides`, telling the user when player.db cannot store them; then the views of `tracks`
        follow (if given)."""
        try:
            self._store_overrides(rows)
        except PlayerDBError as exc:
            self.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            return False
        if tracks is not None:
            self._reapply(tracks)
        return True

    def apply_garbled_fixes(self, picks: list[tuple]) -> bool:
        """picks: [(track, {field: repaired value})] -> player overrides."""
        rows = []
        for t, fx in picks:
            form = {("track_no" if f == "track_number" else f): v for f, v in fx.items()}
            rows.append(overrides.override_for(t, self._ov.get(self._key(t)), form))
        if not self.save_overrides(rows, [t for t, _fx in picks]):
            return False
        self._refresh_sidebar()
        self.refresh()
        self._refresh_queue()
        self._update_now_playing()
        self.show_toast(trn("Repaired the tags of {n} song in moum player. The file is not changed.",
                            "Repaired the tags of {n} songs in moum player. The files are not changed.", len(picks)),
                        6000, dot="ACC")
        return True

    def edit_album(self, key: str, pick_artwork: bool = False) -> None:
        a = self.cache.album_by_key(key)
        if a is None or not a.tracks:
            return
        ts = list(a.tracks)
        aas = {t.album_artist for t in ts if t.album_artist}
        artists = {t.artist for t in ts if t.artist}
        album_artist = aas.pop() if len(aas) == 1 else (artists.pop() if len(artists) == 1 and not aas else "")
        genres = [t.genre for t in ts if t.genre]
        srcs = {t.source for t in ts}
        values = {"album": a.name, "album_artist": album_artist, "year": a.year,
                  "genre": max(set(genres), key=genres.count) if genres else "",
                  "source": srcs.pop() if len(srcs) == 1 and "" not in srcs else None}
        folders = {str(Path(t.path).parent) for t in ts}
        folder = folders.pop() if len(folders) == 1 else (os.path.commonpath(list(folders)) if folders else "")
        file_text = f"{plural(len(ts), 'file')}" + (f" · {folder}" if folder else "")
        from ...library import mojibake

        garbled = {k: s for k, (_v, s) in mojibake.check(values).items()}
        pv, pm = self._purchase_values(ts)
        values.update(pv)
        panel = EditPanel("album", a.name or tr("(No album)"), values, file_text, art_name=a.name,
                          art_path=self.cache.art_path(ts[0]), can_remove_art=any(t.art_file for t in ts),
                          read_only_reason=self._read_only_reason(), garbled=garbled, mixed=pm)
        panel.change_artwork.connect(self._pick_artwork)
        panel.remove_artwork.connect(self._drop_artwork)
        self._show_edit("album", ts, panel)
        if pick_artwork:
            QTimer.singleShot(0, self._pick_artwork)

    def _show_edit(self, kind: str, tracks: list[lm.Track], panel: EditPanel) -> None:
        from ..bg_job import refuse_if_busy

        if refuse_if_busy(self):
            return
        self.close_overlay()
        self._edit = {"kind": kind, "tracks": tracks, "panel": panel, "art": None}
        panel.tags.setChecked(bool(self.settings.get("write_tags")))          # remembered; default on
        panel.add_source_cb = self.add_source if self.pdb.writable else None
        if not self.pdb.writable:
            panel.add_chip.setEnabled(False)
            panel.add_chip.setToolTip(self._read_only_reason())
        panel.tags.toggled.connect(lambda on: self.set_setting("write_tags", bool(on)))
        panel.save_requested.connect(self._edit_save)
        panel.cancel_requested.connect(self.close_overlay)
        self._open_overlay(panel, tr("Edit album") if kind == "album" else tr("Edit properties"))
        panel.first_field().setFocus(Qt.FocusReason.PopupFocusReason)
        panel.first_field().selectAll()

    def _open_overlay(self, panel, name: str, bg: str = "PAPER") -> None:
        self._focus_before = QApplication.focusWidget()
        self.overlay = Overlay(self.centralWidget(), panel, name, bg=bg)
        self.overlay.cancelled.connect(self.close_overlay)
        self.overlay.show()
        self.overlay.raise_()
        if self.toast.isVisible():
            self.toast._place()                       # out of the new panel's way
            self.toast.raise_()
        if self._settings_sec is not None:            # a panel opened from the Settings window: show it
            self.raise_()
            self.activateWindow()

    def close_overlay(self) -> None:
        ov = self.overlay
        if ov is not None and getattr(ov.panel, "busy", lambda: False)():
            ov.panel.cancel()                         # installing ffmpeg: Esc / outside = Cancel, first
            return
        self.overlay = None
        self._edit = None
        self._settings_sec = None
        if ov is not None:
            ov.hide()
            ov.deleteLater()
            fb = self._focus_before
            try:
                if fb is not None and fb.isVisible():
                    fb.setFocus()
            except RuntimeError:                      # deleted meanwhile (shell rebuilt)
                pass

    def _pick_artwork(self) -> None:
        ed = self._edit
        if ed is None or ed["kind"] not in ("album", "multi"):
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Change artwork"), str(Path(ed["tracks"][0].path).parent),
                                              tr("Images") + " (*.jpg *.jpeg *.png)")
        if path:
            self.set_pending_artwork(Path(path).read_bytes() if Path(path).is_file() else b"")

    def set_pending_artwork(self, data: bytes) -> bool:
        """Edit album: show `data` (JPEG / PNG bytes) as the new cover; stored on Save."""
        ed = self._edit
        if ed is None or ed["kind"] not in ("album", "multi"):
            return False
        img = QImage.fromData(data)
        if img.isNull():
            self.show_toast(tr("This file is not an image moum player can read (JPEG or PNG)."))
            return False
        ed["art"] = (data, img.width(), img.height())
        ed["panel"].art.set_image(img)
        ed["panel"].art_remove.setEnabled(True)
        return True

    def _drop_artwork(self) -> None:
        ed = self._edit
        if ed is None or ed["kind"] not in ("album", "multi"):
            return
        ed["art"] = "remove"
        panel = ed["panel"]
        panel.art.set_image(None)
        panel.art.set_art(panel.art.name, ed["tracks"][0].path)      # the file's own cover again
        panel.art_remove.setEnabled(False)

    def _edit_save(self, vals: dict, write_tags: bool) -> None:
        ed = self._edit
        if ed is None:
            return
        self._commit_edit(vals, write_tags)

    def _commit_edit(self, vals: dict, write_tags: bool) -> bool:
        ed = self._edit
        if ed is None:
            return False
        kind, tracks, panel, art = ed["kind"], ed["tracks"], ed["panel"], ed["art"]
        changed = panel.changed_fields(vals)
        art_id = None
        try:
            if isinstance(art, tuple):
                art_id = self.pdb.add_artwork(*art)
            rows = []
            for t in tracks:
                # several songs: only what was changed here (a "Mixed" field left empty stays as it is)
                form = {k: v for k, v in vals.items() if k in changed} if kind == "multi" else dict(vals)
                if kind == "album":                         # purchase details: only what was changed here
                    form = {k: v for k, v in form.items() if k not in PURCHASE_KEYS or k in changed}
                if "disc_total" in form and "disc_total" not in changed:
                    del form["disc_total"]                  # the file's total is shown, not the player's own value
                if form.get("album_artist") and form["album_artist"] == form.get("artist", t.artist):
                    form["album_artist"] = ""                 # same as the artist: not an override
                o = overrides.override_for(t, self._ov.get(self._key(t)), form)
                if art == "remove":
                    o.artwork_id = None
                elif art_id is not None:
                    o.artwork_id = art_id
                rows.append(o)
            self._store_overrides(rows)
        except PlayerDBError as exc:
            self.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            return False
        if art_id is not None:
            self._art_files = self.pdb.artwork_files()
        stars = panel.rating_change()
        if stars is not None:                               # U-9: the stars picked here, as from the song menu
            self.set_stars(tracks, stars)
        self._reapply(tracks)
        items = self._edit_tag_items(kind, tracks, changed, art) if write_tags else []
        self.close_overlay()
        f = self.filter
        if kind == "album" and f and f[0] == "album":
            self.filter = ("album", album_key(tracks[0]))      # the album may have a new name
        self._refresh_sidebar()
        self.refresh()
        self._refresh_queue()
        self._update_now_playing()
        if items:
            self._write_edit_tags(items)
        return True

    def _write_edit_tags(self, items: list) -> object:
        """Write the Edit dialog's tags on a worker thread behind a progress panel (review A8 / B16: a whole
        album of FLAC files is copied while it is written, which froze the window). The library is already
        saved; the toast says how the files went. Returns the job (None when another task is running)."""
        from ...library import tag_writer as tw
        from ..bg_job import run_in_overlay

        log = tw.log_path_for(self.pdb.path)

        def work(step, cancelled):
            res = tw.write_files(items, log, cancelled, step)
            self.request_deck_rescan(res.written)          # worker thread: deck_rescan has its own connection
            return res

        keys = {path_key(it[0]) for it in items}

        def done(res, cancelled):
            if isinstance(res, Exception):
                self.show_toast(tr("Saved to the moum player library, but the tags could not be written: {detail}",
                                   detail=str(res)), 6000, dot="WARN")
                self.mark_tags_pending(keys)
                return
            done_keys = {path_key(p) for p in list(res.written) + list(res.unchanged)}
            self.mark_tags_pending(keys - done_keys)       # failed / stopped ones stay listed first
            self.tags_pending -= done_keys
            for path, why in res.failed:
                logger.info("tag write failed for %s: %s", path, why)
            written, failed = len(res.written), len(res.failed)
            if cancelled and written + len(res.unchanged) + failed < len(items):
                self.show_toast(tr("Saved to the moum player library. Stopped: {i} of {n} files have the new tags, "
                                   "the rest were not changed.", i=written, n=len(items)), 6000, dot="WARN")
            elif failed:
                self.show_toast(tr("Saved to the moum player library, but the tags of {n} file(s) could not be "
                                   "written.", n=failed))
            elif written:
                self.show_toast(trn("Saved. The tags of {n} file were written.",
                                    "Saved. The tags of {n} files were written.", written), 5000, dot="ACC")

        job = run_in_overlay(self, tr("Write tags to files"), tr("Writing the tags into the files…"), work, done)
        if job is None:                                    # another task is running: the library is saved anyway
            self.mark_tags_pending(keys)                   # Edit › Write tags to files… lists these first (E4)
            logger.warning("tags not written (another task was running), %d file(s): %s", len(items),
                           "; ".join(str(it[0]) for it in items))
            self.show_toast(tr("Saved to the moum player library. The tags were not written because another task "
                               "is running: use Edit › Write tags to files… later (these songs are listed first there)."), 8000, dot="WARN")
        return job

    def _edit_tag_items(self, kind: str, tracks, changed: set, art) -> list:
        """Edit properties / album: what the dialog changed (a single song: everything it shows), as
        tag_writer.write_files items [(path, values, cover)]."""
        from ...library import tag_writer as tw

        cover = art[0] if isinstance(art, tuple) else None
        items = []
        for t in tracks:
            if not tw.can_write(t.path):
                continue
            if kind == "track":
                scope = ("title", "artist", "album_artist", "album", "genre", "track_no", "year", "label", "catalog_no",
                         "disc_no", "composer", "comment") + (("disc_total",) if "disc_total" in changed else ())
            elif kind == "multi":
                scope = tuple(k for k in ("artist", "album_artist", "album", "genre", "year", "label", "catalog_no",
                                          "disc_no", "disc_total", "composer", "comment") if k in changed)
            else:
                scope = ("album", "album_artist", "genre", "year") + tuple(
                    k for k in ("label", "catalog_no") if k in changed)
            now = {"track_no": t.track_number, "disc_no": t.disc_number}
            # what the dialog shows; an emptied field deletes its tag only when it was emptied here
            vals = {}
            for k in scope:
                v = now[k] if k in now else getattr(t, k)
                if v not in ("", None) or k in changed:
                    vals[k] = v
            if kind == "track":
                vals.update({k: v for k, v in tw.values_from_track(t).items() if k in ("disc_no", "bpm", "key")})
            if tw.is_various(t.album_artist) and "album_artist" in vals:
                vals["compilation"] = True
            if vals or cover:
                items.append((t.path, vals, cover))
        return items

    def _deck_rescan_target(self):
        """(UI thread) where a rescan request goes: (deck db path, its change watcher or None), or None when no
        request may be written (the player is read-only, deck's library is missing)."""
        if self.pdb.read_only or self._db_state == lm.MISSING:
            return None
        db = self.deck_db_path()
        w = self._deck_watch
        return db, (w if w is not None and w.path == db else None)

    def _note_rescan_target(self) -> None:
        """(UI thread) keep a copy of the target for worker threads, so they never read this window's changing
        state themselves (review A20). Refreshed when a job starts and at every tick."""
        try:
            self._rescan_target = (self._deck_rescan_target(),)
        except Exception:  # noqa: BLE001
            self._rescan_target = None

    def request_deck_rescan(self, paths) -> int:
        """After tags were written into `paths`: ask moum deck (this PC's library) to re-read them. Only the files
        that are deck songs; nothing when the deck DB is missing or the player is read-only. Safe on a worker
        thread: it uses the target noted on the UI thread (library/deck_rescan.py opens its own connection; the
        watcher locks itself and a closed one simply moves nothing). Never raises."""
        try:
            paths = list(paths)
            if not paths:
                return 0
            from ...library import deck_rescan

            import threading

            # on the UI thread wait only briefly: a dropped request is picked up by deck's next Rescan anyway
            ui = threading.current_thread() is threading.main_thread()
            noted = None if ui else self._rescan_target
            target = noted[0] if noted is not None else self._deck_rescan_target()
            if target is None:
                return 0
            db, w = target
            # our own rescan_requests commit must not make the player re-read deck's whole library
            return deck_rescan.request_rescan(db, paths, 250 if ui else None, watcher=w)
        except Exception:
            logger.info("deck rescan request failed", exc_info=True)
            return 0

    def _reapply(self, tracks: list[lm.Track]) -> None:
        """Put the player's values on `tracks` again and refresh the visible list."""
        for t in tracks:
            overrides.apply_one(t, self._ov.get(self._key(t)), self._art_files)
        removed = self._removed_ids
        self.cache.update([t for t in self._deck_tracks if t.id not in removed], tracks)

    def tag_undo_plans(self, entries, keep_cover=()) -> dict:
        """Edit › Undo tag writes…: for each log entry (a file that is restored / about to be) what to set back in
        the player's own values - {path: library.tag_undo.LibraryUndo}. Reads only."""
        from ...library import tag_undo

        want = {self._key_of(e["path"]): e for e in entries}
        tracks = {k: t for t in self._deck_tracks if (k := self._key(t)) in want}
        rows = {r.key: r for r in self._own_rows if r.key in want}
        return {e["path"]: tag_undo.plan_one(e, tracks.get(k), self._ov.get(k), rows.get(k), self._art_files,
                                             e["path"] in keep_cover) for k, e in want.items()}

    @staticmethod
    def _key_of(path: str) -> str:
        return path_key(path)

    def apply_tag_undo(self, plans: dict) -> bool:
        """Save what `tag_undo_plans` worked out (UI thread: the only writer of player.db) and refresh the views."""
        todo = [p for p in plans.values() if p.changed]
        rows = [p.override for p in todo if p.override is not None]
        lib = {self._key_of(p.path): p.lib_values for p in todo if p.lib_values}
        if not rows and not lib:
            return True
        try:
            if rows:
                self._store_overrides(rows)
            if lib:
                self.pdb.set_library_values(lib)
        except PlayerDBError as exc:
            self.show_toast(tr("The changes could not be saved: {detail}", detail=str(exc)))
            return False
        self._own_changed()
        return True

    def remove_from_library(self, tracks=None, from_library: bool = False) -> None:
        """Edit › Remove from library (Del): hidden in moum player only - the files and moum deck's
        database are not touched. Undo in the toast (decision D13)."""
        if self.overlay is not None:
            return
        if not from_library and self.filter and self.filter[0] == "pp":             # Del on one of my playlists: out of the playlist only
            return self.remove_from_player_playlist(tracks)
        tracks = list(tracks) if tracks else self._selected_tracks()
        if not tracks:
            return
        if not self._set_removed(tracks, True):
            return
        self._refresh_sidebar()
        self.refresh()
        n = len(tracks)
        self.show_toast(trn("Removed {n} song from the library. The file and moum deck are not changed.",
                            "Removed {n} songs from the library. The files and moum deck are not changed.", n),
                        9000, actions=[("Undo", lambda ts=tracks: self.undo_remove(ts), True)], dot="ACC",
                        kind="removed")

    def undo_remove(self, tracks: list[lm.Track]) -> None:
        if self._set_removed(tracks, False):
            self._refresh_sidebar()
            self.refresh()

    def _set_removed(self, tracks: list[lm.Track], on: bool) -> bool:
        rows = []
        for t in tracks:
            o = (self._ov.get(self._key(t)) or Override(path=t.path)).copy()
            o.path, o.removed = t.path, on
            rows.append(o)
        if not self.save_overrides(rows):
            return False
        ids = {t.id for t in tracks}
        self._removed_ids = (self._removed_ids | ids) if on else (self._removed_ids - ids)
        self._reapply(tracks)
        return True
