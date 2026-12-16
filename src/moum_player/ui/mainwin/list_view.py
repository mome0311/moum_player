"""MainWindow: the list."""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QPoint

from ...library import models as lm
from ...library import overrides
from ...library.cache import album_key
from ...library import purchase_sources as psrc
from ..grid import Card
from ..i18n import tr, trn
from ..song_list import OPTIONAL, fmt_time
from ..theme import px
from ..widgets import PopupMenu, add_action

from .common import VIEW_NAMES, plural, total_text

logger = logging.getLogger(__name__)


class ListViewMixin:
    # ==== the list ===============================================================================================
    def current_tracks(self) -> list[lm.Track]:
        """The songs of the current songs-like page (Songs, artist, playlist, album), filtered by
        the search and sorted (not for albums / playlists: fixed order) - the mock-up's list()."""
        c, f, q = self.cache, self.filter, self._q.strip()
        fixed = False
        if f is not None and f[0] == "artist":
            ar = c.artist_entry(f[1])
            own = ar.tracks if ar else []
            if q:
                own = c.search(q, within=own)
            return self._by_album(c.sort(own, "album_order"))
        if f is None:
            base = None
        elif f[0] == "album":
            a = c.album_by_key(f[1])
            base, fixed = (list(a.tracks) if a else []), True
        elif f[0] == "src":
            base = [t for t in c.tracks if t.source == f[1]]
        elif f[0] == "genre":
            want = f[1].casefold()
            base = [t for t in c.tracks if t.genre.strip().casefold() == want]
        elif f[0] == "pp":
            base, fixed = self.player_playlist_tracks(f[1]), True
        else:
            p = c.playlist_by_id(f[1])
            base, fixed = (c.playlist_tracks(p) if p else []), True
        if base is None:
            if not q:
                return c.sorted_all(self.sort_key, self.sort_desc)
            tracks = c.search(q)
        else:
            tracks = c.search(q, within=base) if q else base
        return tracks if fixed else c.sort(tracks, self.sort_key, self.sort_desc)

    @staticmethod
    def _by_album(tracks: list[lm.Track]) -> list[lm.Track]:
        """An artist's songs album by album (U-17): the albums by year (no year last) then name, each in its own
        disc / track order; songs with no album come last."""
        groups: dict[str, list[lm.Track]] = {}
        for t in tracks:
            groups.setdefault(album_key(t) if t.album else "", []).append(t)

        def order(item):
            k, ts = item
            yrs = [t.year for t in ts if t.year]
            return (k == "", min(yrs) if yrs else 9999, ts[0].album.casefold())
        return [t for _k, ts in sorted(groups.items(), key=order) for t in ts]

    def genres(self) -> list[tuple[str, int]]:
        """(genre, songs) for the genres in the library, the biggest first. The same genre spelt in other letter
        cases is one (shown as it is written most often); songs with no genre are not listed."""
        spell: dict[str, dict[str, int]] = {}
        for t in self.cache.tracks:
            g = t.genre.strip()
            if g:
                d = spell.setdefault(g.casefold(), {})
                d[g] = d.get(g, 0) + 1
        out = [(max(d, key=lambda k: (d[k], k)), sum(d.values())) for d in spell.values()]
        return sorted(out, key=lambda x: (-x[1], x[0].casefold()))

    def open_genre(self, name: str) -> None:
        """Songs of one genre (the Genre pill of the Songs page)."""
        self._return = None
        self.view, self.filter = "songs", ("genre", name)
        self.refresh()

    def _genre_menu(self) -> None:
        m = PopupMenu("checks", self, width=240)
        cur = self.filter[1].casefold() if self.filter and self.filter[0] == "genre" else None
        a = add_action(m, tr("All genres"), checkable=True, checked=cur is None)
        a.triggered.connect(lambda _on=False: self.clear_filter())
        m.addSeparator()
        for name, n in self.genres():
            a = add_action(m, f"{name}  ({n:,})", checkable=True, checked=name.casefold() == cur)
            a.triggered.connect(lambda _on=False, g=name: self.open_genre(g))
        btn = self.page.genre_btn
        g = btn.mapToGlobal(QPoint(btn.width(), btn.height() + px(8)))
        m.adjustSize()
        m.popup_at(QPoint(g.x() - px(240), g.y()))
        self._open_popup = m

    def _source_tracks(self) -> list[lm.Track] | None:
        """The songs of the SOURCES page shown (None: not on a source page)."""
        f = self.filter
        return [t for t in self.cache.tracks if t.source == f[1]] if f and f[0] == "src" else None

    def _artist_art(self, tracks: list[lm.Track]) -> str | None:
        """An artist's picture: the cover of their album with the most songs (songs on an album
        first, so a lone single does not stand for the artist)."""
        if not tracks:
            return None
        by_album: dict[str, list[lm.Track]] = {}
        for t in tracks:
            by_album.setdefault(album_key(t) if t.album else "", []).append(t)
        best = max(by_album.items(), key=lambda kv: (bool(kv[0]), len(kv[1])))[1]
        return self.cache.art_path(best[0])

    def _cards(self) -> list[Card]:
        c, q = self.cache, self._q.strip()
        keep = {t.id for t in c.search(q)} if q else None
        scope = self._source_tracks()
        in_scope = {t.id for t in scope} if scope is not None else None
        if in_scope is not None:
            keep = in_scope if keep is None else keep & in_scope
        cards: list[Card] = []
        if self.view == "albums":
            for a in self.albums():
                if keep is not None and not any(t.id in keep for t in a.tracks):
                    continue
                sub = " · ".join(x for x in (a.artist, str(a.year) if a.year else "") if x)
                cards.append(Card(a.name or tr("(No album)"), sub, plural(len(a.tracks), "song"), fmt_time(a.duration),
                                  a.name, c.art_path(a.tracks[0]) if a.tracks else None,
                                  payload=("album", album_key(a.tracks[0]) if a.tracks else "")))
        elif self.view == "artists":
            for ar in c.artists():
                if keep is not None and not any(t.id in keep for t in ar.tracks):
                    continue
                ts = ar.tracks if in_scope is None else [t for t in ar.tracks if t.id in in_scope]
                n_albums = ar.album_count if in_scope is None else len({k for k in map(album_key, ts) if k})
                # songs with no album are not an album: never "0 albums · 1 song", just "1 song"
                bits = [(f"{plural(n_albums, 'album')} · " if n_albums else "") + plural(len(ts), 'song')] if ts else []
                cards.append(Card(ar.name or tr("(Unknown artist)"), " · ".join(bits),
                                  ts[0].album if ts else "",
                                  fmt_time(sum(t.duration for t in ts)), ar.name,
                                  self._artist_art(ar.tracks),
                                  circle=True, payload=("artist", ar.name)))
        else:
            for pid, name, ts in self.player_playlists():
                if keep is not None and not any(t.id in keep for t in ts):
                    continue
                cards.append(Card(name, plural(len(ts), 'song'), "", fmt_time(sum(t.duration for t in ts)), name,
                                  self.cache.art_path(ts[0]) if ts else None, payload=("pp", pid)))
            for p in self.playlists():
                ts = c.playlist_tracks(p)
                if keep is not None and not any(t.id in keep for t in ts):
                    continue
                cards.append(Card(p.name, f"{plural(len(ts), 'song')} · moum deck", tr("Read-only"),
                                  fmt_time(sum(t.duration for t in ts)), p.name, None, payload=("pl", p.id)))
        return cards

    def refresh(self) -> None:
        pg, c, f, q = self.page, self.cache, self.filter, self._q.strip()
        empty_lib = not c.tracks
        src = f is not None and f[0] == "src"
        group = (f is None and self.view in ("albums", "artists", "playlists")) or (
            src and self.view in ("albums", "artists"))
        pg.set_scope(self.view if src else None)
        pg.set_new_playlist(self.view == "playlists" and f is None)
        pg.set_album_sort(self.album_sort() if group and self.view == "albums" and c.tracks else None)
        if f and f[0] == "album":
            a = c.album_by_key(f[1])
            if a is None:                                   # album gone after a reload
                self.view, self.filter = "albums", None
                return self.refresh()
            pg.set_header("", "", True, None, True, False, heading=False)      # U-16: the hero has the name
        elif f and f[0] == "pl":
            p = c.playlist_by_id(f[1])
            if p is None:
                self.view, self.filter = "playlists", None
                return self.refresh()
            ts = c.playlist_tracks(p)
            pg.set_header(p.name, f"{plural(len(ts), 'song')} · {total_text(sum(t.duration for t in ts))}",
                          False, None, True, False)
        elif f and f[0] == "pp":
            if f[1] not in self._ppl:
                self.view, self.filter = "playlists", None
                return self.refresh()
            ts = self.player_playlist_tracks(f[1])
            pg.set_header(self.player_playlist_name(f[1]),
                          f"{plural(len(ts), 'song')} · {total_text(sum(t.duration for t in ts))}",
                          False, None, True, False)
        elif f and f[0] == "artist":
            ar = c.artist_entry(f[1])
            if ar is None:                                  # gone after a reload / a change of the grouping
                self.view, self.filter = "artists", None
                return self.refresh()
            ts = ar.tracks
            sub = f"{plural(len(ts), 'song')} · {total_text(sum(t.duration for t in ts))}" if ts else ""
            pg.set_header(ar.name or tr("(Unknown artist)"), sub, False, tr("Artist: {name}", name=ar.name), True,
                          False)
        elif f and f[0] == "genre":
            ts = self.current_tracks()
            pg.set_header(tr("Songs"), f"{plural(len(ts), 'song')} · {total_text(sum(t.duration for t in ts))}", False,
                          tr("Genre: {name}", name=f[1]), True, False)
        elif f and f[0] == "src":
            ts = [t for t in c.tracks if t.source == f[1]]
            if self.view == "albums":
                sub = plural(len({album_key(t) for t in ts}), "album")
            elif self.view == "artists":
                sub = plural(len(c.group_artists(ts)), "artist")
            else:
                sub = f"{plural(len(ts), 'song')} · {total_text(sum(t.duration for t in ts))}"
            spent: dict[str, float] = {}                  # what the source's songs cost (per currency)
            for t in ts:
                if t.price is not None:
                    spent[t.currency or "JPY"] = spent.get(t.currency or "JPY", 0.0) + t.price
            if spent:
                sub += " · " + " + ".join(overrides.format_price(v, k) for k, v in sorted(spent.items()))
            grid = self.view in ("albums", "artists")
            pg.set_header(psrc.source_label(f[1]), sub, False, None, not grid, grid and bool(ts))
        elif self.view == "songs":
            n = len(c.tracks)
            sub = tr("{shown} of {total}", shown=f"{len(self.current_tracks()):,}", total=plural(n, "song")) if q else (
                f"{plural(n, 'song')} · {total_text(sum(t.duration for t in c.tracks))}" if n else plural(0, "song"))
            pg.set_header(tr("Songs"), sub, False, None, not empty_lib, False)
        else:
            n = {"albums": c.album_count(), "artists": c.artist_count(),
                 "playlists": len(c.playlists) + len(self._ppl)}[self.view]
            pg.set_header(VIEW_NAMES[self.view](), plural(n, self.view[:-1]), False, None, False, not empty_lib)

        pg.set_genre_button(not empty_lib and self.view == "songs" and (f is None or f[0] == "genre") and
                            bool(self.genres()), f[1] if f and f[0] == "genre" else "")
        if empty_lib:
            pg.show_page("empty")
            self._list_tracks = []
            self.songs_pane.tmodel.set_tracks([])
        elif group:
            cards = self._cards()
            if q and not cards:
                pg.zero.set_query(q)
                pg.show_page("zero")
            else:
                self.grid.cmodel.set_cards(cards)
                self.grid.set_mode(self.grid_mode)
                pg.show_page("grid")
        else:
            tracks = self.current_tracks()
            self._list_tracks = tracks
            if q and not tracks:
                pg.zero.set_query(q)
                pg.show_page("zero")
            elif f and f[0] == "album":
                a = c.album_by_key(f[1])
                self._fill_hero(a)
                self.album_pane.tmodel.set_tracks(tracks)
                pg.show_page("album")
            else:
                view = self.songs_pane
                view.tmodel.numbered = True
                view.tmodel.album_sections = bool(f and f[0] == "artist")      # U-17
                view.set_tracks(tracks)
                hdr = pg.songs.header
                hdr.sortable = not (f and f[0] in ("pl", "pp", "artist"))
                hdr.set_sort(self.sort_key, self.sort_desc)
                pg.show_page("songs")
        self._select_sidebar()
        self._update_current_marker()

    def _fill_hero(self, a: lm.AlbumInfo) -> None:
        formats = {(t.file_format or Path(t.path).suffix.lstrip(".")).upper() for t in a.tracks}
        formats.discard("")
        srcs = {t.source for t in a.tracks}
        src = "" if srcs == {""} else (psrc.source_label(srcs.pop()) if len(srcs) == 1 else tr("Mixed"))   # M9
        kicker = tr("Album") + (" · " + src if src else "") + (
            " · " + (formats.pop() if len(formats) == 1 else tr("Mixed")) if formats else "")
        genres = [t.genre for t in a.tracks if t.genre]
        genre = max(set(genres), key=genres.count) if genres else ""
        labels = {t.label for t in a.tracks if t.label}
        cats = {t.catalog_no for t in a.tracks if t.catalog_no}
        lab = labels.pop() if len(labels) == 1 else ""
        cat = cats.pop() if len(cats) == 1 else ""
        discs = len({t.disc_number or 1 for t in a.tracks})
        meta = " · ".join(x for x in (str(a.year) if a.year else "", genre, lab, cat,
                                      trn("{n} disc", "{n} discs", discs) if discs >= 2 else "") if x)
        n = len(a.tracks)
        meta = (meta + " · " if meta else "") + f"{plural(n, 'song')}{tr(', ')}{total_text(a.duration)}"
        self.page.album.hero.set_album(a.name or tr("(No album)"), a.artist, kicker, meta,
                                       self.cache.art_path(a.tracks[0]) if a.tracks else None)

    def _header_sort(self, key: str, desc: bool) -> None:
        self.sort_key, self.sort_desc = key, desc
        self.settings.set("sort_key", key)
        self.settings.set("sort_desc", desc)
        self.refresh()

    def _columns_menu(self) -> None:
        m = PopupMenu("checks", self, width=200)
        hidden = not self.settings.get("show_bpm_key")
        for k in OPTIONAL:
            off = hidden and k in ("bpm", "key")
            a = add_action(m, {"album": tr("Album"), "genre": tr("Genre"), "year": tr("Year"),
                               "albumartist": tr("Album artist"), "composer": tr("Composer"),
                               "comment": tr("Comment"), "format": tr("File format"), "bpm": tr("BPM"), "key": tr("Key"), "src": tr("Source"), "added": tr("Added"),
                               "label": tr("Label"), "cat": tr("Catalog #"), "bought": tr("Purchased"),
                               "price": tr("Price"), "plays": tr("Plays"), "played": tr("Last played"),
                               "skips": tr("Skips"), "rating": tr("Rating")}[k],
                           checkable=True, checked=self.cols.get(k, False) and not off, enabled=not off,
                           tip=tr("Turned off in Settings › moum deck › Show BPM and key.") if off else "")
            a.toggled.connect(lambda on, k=k: self.set_column(k, on))
        btn = self.page.columns_btn
        g = btn.mapToGlobal(QPoint(btn.width(), btn.height() + px(8)))
        m.adjustSize()
        inner_w = px(200)
        m.popup_at(QPoint(g.x() - inner_w, g.y()))
        self._open_popup = m

    def set_column(self, key: str, on: bool) -> None:
        self.cols[key] = bool(on)
        self.settings.set("columns", dict(self.cols))
        self._apply_cols()

    def effective_cols(self) -> dict:
        """The Columns choice, without BPM / Key when Settings › moum deck › Show BPM and key is off."""
        c = dict(self.cols)
        if not self.settings.get("show_bpm_key"):
            c["bpm"] = c["key"] = False
        return c

    def _apply_cols(self) -> None:
        for v in (self.songs_pane, self.album_pane):
            v.set_cols(self.effective_cols())
