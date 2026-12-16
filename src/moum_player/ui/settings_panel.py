"""Settings window body (ui/settings_window.py): a --tile strip of icon tabs (General / Playback / Library /
Import / Convert / moum deck / Tags / Online / Export / Advanced; icon above a short label, selected = accent
colour) with a search field under it (review U-28: rows that do not match hide, tabs with none fade), one scrolling --paper page per tab and a footer with Close. A page is a list of rows: label 15/700 + hint
13/500 --mute on the left, the control on the right, a 1 px --raised rule.

Everything applies at once and is saved at once (MainWindow.set_setting & co.). What moum player
cannot do yet is shown but disabled, with the reason as the tooltip (request §3)."""
from __future__ import annotations

import os
import unicodedata

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetricsF, QKeySequence, QPainterPath, QShortcut
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QScrollArea, QStackedWidget, QVBoxLayout,
                               QWidget)

from .. import __version__
from ..library import skip_folders
from . import health_check_ui, icons, theme
from . import i18n
from .i18n import tr, tr_heading, trn
from .import_panel import LAYOUT_LABELS
from .theme import px, pxf, qc
from .widgets import (Dot, PillButton, SearchBox, Segmented, Slider, Text, Toggle, _Button, _Glyph, breakable, elide,
                      painter, plain_tip, text_width, wrap_label)

# The tabs of the Settings window (iTunes-style: an icon above a short label, translated in Japanese).
# Review U-7: Library had about 25 rows (CD import, convert and the purchase sources too), so adding music and
# converting have their own tabs.
SECTIONS = (("general", "General"), ("playback", "Playback"), ("library", "Library"), ("import", "Import"),
            ("convert", "Convert"), ("deck", "moum deck"), ("tags", "Tags"), ("online", "Online"),
            ("export", "Export"), ("advanced", "Advanced"))
TAB_ICONS = {"general": "tab_general", "playback": "tab_playback", "library": "tab_library", "import": "tab_import",
             "convert": "tab_convert", "deck": "tab_deck", "tags": "tab_tags", "online": "tab_online",
             "export": "tab_export", "advanced": "tab_advanced"}
ALIASES = {"keys": "advanced", "about": "advanced", "sources": "import"}       # Help › Keyboard shortcuts / About open Advanced
TAB_W, TAB_H = 80, 66

# The keyboard list (Advanced tab, F1): (label, the window's actions it stands for, key text for the rows that are
# not one action or have no action). A row with exactly one action shows that action's own key, so the list cannot
# drift from the real shortcuts; tests check that every shortcut of the window is covered by a row.
KEY_ROWS = (
    ("Play / pause", ("play",), ""), ("Seek 5 s", ("seek_back", "seek_fwd"), "← →"),
    ("Select", (), "↑ ↓"), ("Play selected", (), "Enter"),
    ("New playlist", ("new_playlist",), ""), ("Add folder", ("add_folder",), ""), ("Import CD", ("import_cd",), ""),
    ("Search", ("find",), ""), ("Select all", ("select_all",), ""), ("Copy", ("copy",), ""),
    ("Remove from library", ("remove",), ""), ("Edit properties", ("edit",), ""),
    ("Rate the selected songs", tuple(f"rate_{n}" for n in range(6)), "Alt 1–5 / 0"),
    ("Reload the list", ("refresh",), ""), ("Export library", ("export",), ""), ("Settings", ("settings",), ""),
    ("Mini player", ("mini",), ""),
    ("Views", ("view_songs", "view_albums", "view_artists", "view_playlists"), "Ctrl 1–4"),
    ("Show the song playing", ("show_playing",), ""),
    ("Queue", ("show_queue",), ""), ("Sidebar", ("toggle_sidebar",), ""),
    ("Display size", ("zoom_in", "zoom_out", "zoom_reset"), "Ctrl + / − / 0"),
    ("Next / previous", ("next", "prev"), "Ctrl → / ←"), ("Shuffle", ("shuffle",), ""),
    ("Volume", ("vol_up", "vol_down"), "Ctrl ↑ ↓"), ("Keyboard shortcuts", ("keys",), ""),
    ("Menus", (), "Alt / F10"),
)


def key_hint(action) -> str:
    """The key text a menu item shows ("Ctrl E"); "" when it has none."""
    text = action.text() if action is not None else ""
    return text.split("\t", 1)[1] if "\t" in text else ""


def shortcut_rows(actions: dict | None) -> list[tuple[str, str]]:
    """[(label, key)] for the keyboard list, from the window's registered actions (`actions_by_name`)."""
    out = []
    for label, names, fixed in KEY_ROWS:
        key = fixed
        if len(names) == 1 and actions:
            key = key_hint(actions.get(names[0])) or fixed
        out.append((label, key))
    return out

LATER = "Not available yet: this comes in a later stage of moum player."
NO_TRAY = "Not available: this computer has no system tray (notification area) to keep moum player in."
NO_AUTOSTART = "Not available: opening at sign-in is not supported on this system."
LATER_FOLDERS = "Not available yet: moum player reads its library from moum deck for now."
UPDATES_OFF = "Not configured: this build of moum player has no update source (release page) set yet."


def _norm(text: str) -> str:
    """For the settings search: one form for full / half width and case, without the zero-width spaces that
    let long paths wrap."""
    return " ".join(unicodedata.normalize("NFKC", str(text)).replace("\u200b", "").casefold().split())


def _wrap(text: str, size: float = 13, weight: int = 500, color: str = "MUTE", line: float = 1.45) -> QLabel:
    """Wrapped text; `line` = the CSS line-height (the extra leading is split above / below)."""
    return wrap_label(text, size, weight, color, line=line)


def pill(text: str, primary: bool = False, h: float = 38, pad: float = 18, size: float = 13) -> PillButton:
    b = PillButton(text, h, (pad, pad), "INK" if primary else "RAISED", "PAPER" if primary else "INK",
                   hover="bright" if primary else "WELL", size=size, weight=700)
    b.setAccessibleName(text)
    return b


def choice_pill(name: str, options: list[tuple[str, str]], current: str, on_change, owner=None) -> PillButton:
    """A --raised pill showing the current choice; a click opens the bar-style menu with the options
    (✓ on the current one) - like the output device pill. For choices too long for a segmented control."""
    from PySide6.QtCore import QPoint

    from .widgets import PopupMenu, add_action

    label = dict(options).get(current, options[0][1] if options else "")
    b = pill(label)
    b.glyph, b.glyph_size, b.gap = "", 0, 0
    b.setAccessibleName(tr(name))
    b.setAccessibleDescription(tr("Selected: {name}", name=label))
    b.choice = current

    def open_menu():
        m = PopupMenu("bar", owner or b.window(), min_width=220)
        for k, lbl in options:
            add_action(m, lbl, lambda _c=False, k=k: on_change(k), checkable=True, checked=k == b.choice)
        m.adjustSize()
        m.popup_at(b.mapToGlobal(QPoint(0, b.height() + px(8))))
        b._menu = m

    b.clicked.connect(open_menu)
    return b


def _after_input(fn):
    """A look change (theme, size, language) rebuilds the shell and closes this Settings window: run it once the
    control has finished handling its click or key, not from inside it (the control would be deleted under its own
    event handler)."""
    return lambda v: QTimer.singleShot(0, lambda: fn(v))


class Row(QWidget):
    """One settings row: label (+ status dot) and hint on the left, controls on the right, a 1 px --raised
    rule under it. `extra` goes under the hint (folders, key list)."""

    def __init__(self, label: str = "", hint: str = "", controls=(), dot: str | None = None, extra: QWidget | None = None,
                 info: bool = False, top: bool = False, tip: str = ""):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, px(16), 0, px(16))
        lay.setSpacing(px(20))
        left = QVBoxLayout()
        left.setSpacing(px(4))
        self.label = None
        if label:
            if info:
                self.label = _wrap(label, 13, 600)
                left.addWidget(self.label)
            else:
                row = QHBoxLayout()
                row.setSpacing(px(8))
                if dot:
                    row.addWidget(Dot(9, dot), 0, Qt.AlignmentFlag.AlignVCenter)
                self.label = Text(label, 15, 700, "INK")
                row.addWidget(self.label, 1)
                left.addLayout(row)
        self.hint = None
        if hint:
            self.hint = _wrap(hint)
            left.addWidget(self.hint)
        if extra is not None:
            left.addSpacing(px(4))
            left.addWidget(extra)
        lay.addLayout(left, 1)
        self.controls = list(controls)
        if self.controls:
            right = QHBoxLayout()
            right.setSpacing(px(8))
            for c in self.controls:
                right.addWidget(c, 0, Qt.AlignmentFlag.AlignVCenter)
            lay.addLayout(right, 0)
            lay.setAlignment(right, Qt.AlignmentFlag.AlignTop if top else Qt.AlignmentFlag.AlignVCenter)
        if tip:
            self.setToolTip(tip)
        name = label or hint
        self.setAccessibleName(f"{label}. {hint}" if label and hint else name)

    def paintEvent(self, e):
        p = painter(self)
        h = max(1.0, pxf(1))
        p.fillRect(QRectF(0, self.height() - h, self.width(), h), qc("RAISED"))


class _FolderRow(QWidget):
    def __init__(self, path: str, removable: bool, tip: str):
        super().__init__()
        self.setFixedHeight(px(40))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(14), 0, px(6), 0)
        lay.setSpacing(px(10))
        lay.addWidget(_Glyph("folder", 16, "MUTE"))
        t = Text(path, 14, 600, "INK")
        t.setToolTip(plain_tip(path))                       # long paths are elided
        lay.addWidget(t, 1)
        self.x = _XButton(tip)
        self.x.setEnabled(removable)
        lay.addWidget(self.x)
        self.setAccessibleName(path)

    def paintEvent(self, e):
        p = painter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("RAISED"))
        p.drawRoundedRect(QRectF(self.rect()), pxf(12), pxf(12))


class _XButton(_Button):
    def __init__(self, tip: str = ""):
        super().__init__()
        self.setFixedSize(px(30), px(30))
        self.setAccessibleName(tr("Remove"))
        if tip:
            self.setToolTip(tip)

    def paintEvent(self, e):
        p = painter(self)
        if not self.isEnabled():
            p.setOpacity(0.45)
        if self.hovered():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("PAPER"))
            p.drawEllipse(QRectF(self.rect()))
        p.setFont(theme.font(16, 500))
        p.setPen(qc("INK" if self.hovered() else "MUTE"))
        p.drawText(QRectF(self.rect()), int(Qt.AlignmentFlag.AlignCenter), "×")


class _KeyItem(QWidget):
    def __init__(self, action: str, key: str):
        super().__init__()
        self.action, self.key = tr(action), tr(key)
        self.setFixedHeight(px(40))
        self.setAccessibleName(f"{self.action}: {self.key}")

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        h = max(1.0, pxf(1))
        p.fillRect(QRectF(0, r.height() - h, r.width(), h), qc("RAISED"))
        kf = theme.font(12, 700)
        kw = text_width(self.key, kf) + pxf(20)
        kh = QFontMetricsF(kf).height() + pxf(6)
        badge = QRectF(r.width() - kw, (r.height() - kh) / 2, kw, kh)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc("RAISED"))
        p.drawRoundedRect(badge, pxf(8), pxf(8))
        p.setFont(kf)
        p.setPen(qc("INK"))
        p.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), self.key)
        f = theme.font(14, 600)
        p.setFont(f)
        avail = badge.x() - pxf(12)
        p.drawText(QRectF(0, 0, avail, r.height()), int(Qt.AlignmentFlag.AlignVCenter), elide(self.action, f, avail))


class _Chip(PillButton):
    """File type chip: on = ink, off = --raised with --mute text."""

    def __init__(self, text: str, on: bool):
        super().__init__(text, 32, (14, 14), "INK" if on else "RAISED", "PAPER" if on else "MUTE", hover=None,
                         size=13, weight=700)
        self.setAccessibleName(tr("{name}: on", name=text) if on else tr("{name}: off", name=text))


class _ValueSlider(QWidget):
    """Crossfade: a 200 px slider (groove 5, knob 15 with a 3 px --paper ring) + the value (44 px)."""

    def __init__(self, value: int, maximum: int, fmt):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(8))
        self.slider = Slider(5, 15, "PAPER", height=24, inset=10.5)
        self.slider.setRange(0, maximum)
        self.slider.setValue(value)
        self.slider.setFixedWidth(px(200 + 21))
        lay.addWidget(self.slider)
        self.val = Text(fmt(value), 14, 700, "INK", Qt.AlignmentFlag.AlignRight, tnum=True)
        self.val.setFixedWidth(px(44))
        lay.addWidget(self.val)
        self.slider.valueChanged.connect(lambda v: self.val.setText(fmt(v)))


class TabButton(_Button):
    """One tab of the Settings window: an icon above a short label. Selected = accent colour on a --raised
    plate; hover = lighter plate."""

    step = Signal(int)

    def __init__(self, key: str, label: str, icon: str):
        super().__init__()
        self.key, self.icon, self.sel, self.dim = key, icon, False, False
        self.setText(label)
        self.setFixedSize(px(TAB_W), px(TAB_H))
        self.setAccessibleName(label)

    def set_selected(self, on: bool) -> None:
        self.sel = on
        self.update()

    def set_dim(self, on: bool) -> None:
        """Nothing on this tab matches the settings search (review U-28)."""
        if self.dim != on:
            self.dim = on
            self.setAccessibleDescription(tr("No matching settings") if on else "")
            self.update()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.step.emit(-1 if e.key() == Qt.Key.Key_Left else 1)
            e.accept()
            return
        super().keyPressEvent(e)

    def paintEvent(self, e):
        p = painter(self)
        r = QRectF(self.rect())
        plate = QPainterPath()
        plate.addRoundedRect(r.adjusted(pxf(1), pxf(1), -pxf(1), -pxf(1)), pxf(12), pxf(12))
        if self.sel:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("RAISED"))
            p.drawPath(plate)
        elif self.hovered():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("RAISED", 0.55))
            p.drawPath(plate)
        tone = "ACC" if self.sel else ("INK" if self.hovered() else ("SOFT" if self.dim else "MUTE"))
        s = pxf(28)
        if self.dim and not self.sel:
            p.setOpacity(0.45)
        icons.draw(p, self.icon, qc(tone).name(), QRectF((r.width() - s) / 2, pxf(8), s, s), self.devicePixelRatioF())
        f = theme.font(12, 700)
        p.setFont(f)
        p.setPen(qc(tone))
        avail = r.width() - pxf(6)
        p.drawText(QRectF(pxf(3), pxf(8) + s + pxf(4), avail, r.height() - pxf(8) - s - pxf(6)),
                   int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), elide(self.text(), f, avail))
        self._focus_ring(p, plate)


class _Band(QWidget):
    """The tab strip (--tile, a rule under it) and the footer (a rule over it)."""

    def __init__(self, top: bool):
        super().__init__()
        self.top = top

    def paintEvent(self, e):
        p = painter(self)
        h = max(1.0, pxf(1))
        if self.top:
            p.fillRect(self.rect(), qc("TILE"))
            p.fillRect(QRectF(0, self.height() - h, self.width(), h), qc("WELL"))
        else:
            p.fillRect(QRectF(0, 0, self.width(), h), qc("RAISED"))


class SettingsPanel(QWidget):
    """The body of the Settings window (ui/settings_window.py): a row of icon tabs, one scrolling page per tab,
    Close. `win` is the MainWindow (reads state, applies changes)."""

    done = Signal()
    section_changed = Signal(str)

    def __init__(self, win, section: str = "general", parent=None):
        super().__init__(parent)
        self.win = win
        section = ALIASES.get(section, section)
        self.section = section if section in dict(SECTIONS) else "general"
        self.setMinimumSize(px(len(SECTIONS) * TAB_W + (len(SECTIONS) - 1) * 2 + 24 + 14), px(420))
        self.setAccessibleName(tr("Settings"))
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        band = _Band(True)
        outer = QVBoxLayout(band)
        outer.setContentsMargins(px(12), px(10), px(12), px(10))
        outer.setSpacing(px(8))
        bl = QHBoxLayout()
        bl.setSpacing(px(2))
        bl.addStretch(1)
        self.nav: dict[str, TabButton] = {}
        for key, label in SECTIONS:
            b = TabButton(key, tr(label), TAB_ICONS[key])
            b.clicked.connect(lambda _c=False, k=key: self.show_section(k))
            b.step.connect(self._step)
            bl.addWidget(b)
            self.nav[key] = b
        bl.addStretch(1)
        outer.addLayout(bl)
        # review U-28: find a setting by its name or description, across every tab
        self.search = SearchBox(tr("Search settings"))
        self.search.setMaximumWidth(px(420))
        self.search.edit.setAccessibleName(tr("Search settings"))
        self.search.edit.textChanged.connect(self._search_changed)
        sl = QHBoxLayout()
        sl.addStretch(1)
        sl.addWidget(self.search, 3)
        sl.addStretch(1)
        outer.addLayout(sl)
        find = QShortcut(QKeySequence.StandardKey.Find, self)
        find.activated.connect(lambda: (self.search.edit.setFocus(), self.search.edit.selectAll()))
        root.addWidget(band)

        self.stack = QStackedWidget()
        self.scrolls: dict[str, QScrollArea] = {}
        for key, _label in SECTIONS:
            sc = QScrollArea()
            sc.setObjectName("bare")
            sc.setWidgetResizable(True)
            sc.setFrameShape(QScrollArea.Shape.NoFrame)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            sc.viewport().setAutoFillBackground(False)
            self.stack.addWidget(sc)
            self.scrolls[key] = sc
        root.addWidget(self.stack, 1)

        foot = _Band(False)
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(px(24), px(10), px(20), px(12))
        fl.setSpacing(px(12))
        self.note = _wrap(tr("Changes apply at once."), 13)
        fl.addWidget(self.note, 1, Qt.AlignmentFlag.AlignVCenter)
        self.done_btn = PillButton(tr("Close"), 38, (20, 20), "INK", "PAPER", hover="bright", size=14, weight=700)
        self.done_btn.setAccessibleName(tr("Close"))
        self.done_btn.clicked.connect(self.done)
        fl.addWidget(self.done_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(foot)
        self.foot = foot

        self._ctl: dict[str, dict[str, QWidget]] = {}
        self._rows: dict[str, list[Row]] = {}
        self._items: dict[str, list[QWidget]] = {}       # every widget of a page, in order (rows and group titles)
        self.controls: dict[str, QWidget] = {}
        self.anchors: dict[str, QWidget] = {}
        self.refresh()
        self._select(self.section)

    def say(self, text: str, dot: str = "WARN", ms: int = 8000, actions=(), kind: str = "", batch: int = 0) -> None:
        """A result of something done here, written in the bottom band (not as a toast on another window), with the
        buttons the toast would have had (Undo); the band goes back to its usual sentence after `ms` (0: stays until
        the next search or message) - review U-19."""
        if getattr(self, "_note_style", None) is None:
            self._note_style = self.note.styleSheet()
        self._clear_say_buttons()
        self.say_kind, self.say_batch = kind, batch           # what the message is about (an unplayable song ...)
        self.note.setText(text)
        self.note.setStyleSheet(f"color: {theme.WARN if dot == 'WARN' else theme.INK}; background: transparent;")
        self.note.setToolTip(text)
        for label, cb, _primary in actions:
            b = pill(tr(label), True, h=34, pad=16)
            b.clicked.connect(lambda _c=False, cb=cb, b=b: (b.setEnabled(False), self._rest_note(), cb()))
            self.foot.layout().insertWidget(self.foot.layout().count() - 1, b)
            self._say_buttons.append(b)
        if getattr(self, "_say_timer", None) is None:
            self._say_timer = QTimer(self)
            self._say_timer.setSingleShot(True)
            self._say_timer.timeout.connect(self._rest_note)
        if ms > 0:
            self._say_timer.start(ms)
        else:
            self._say_timer.stop()

    def _clear_say_buttons(self) -> None:
        for b in getattr(self, "_say_buttons", []):
            self.foot.layout().removeWidget(b)
            b.hide()
            b.deleteLater()
        self._say_buttons = []

    def _rest_note(self) -> None:
        """The band as it is when nothing was just said: the usual sentence, or what the settings search found."""
        if getattr(self, "_say_timer", None) is not None:
            self._say_timer.stop()
        self._clear_say_buttons()
        self.say_kind = ""
        q = self.search.edit.text().strip()
        if q and not any(self.matches(k) for k, _l in SECTIONS):
            self.note.setText(tr("No settings match “{q}”.", q=q))
        else:
            self.note.setText(tr("Changes apply at once."))
        self.note.setStyleSheet(getattr(self, "_note_style", None) or self.note.styleSheet())
        self.note.setToolTip("")

    def paintEvent(self, e):
        painter(self).fillRect(self.rect(), qc("PAPER"))

    def sizeHint(self):
        return QSize(px(900), px(680))

    @property
    def rows(self) -> list[Row]:
        return [r for k, _l in SECTIONS for r in self._rows.get(k, [])]

    # ---- tabs ----------------------------------------------------------------------------------------
    def _select(self, key: str) -> None:
        self.section = key
        for k, b in self.nav.items():
            b.set_selected(k == key)
        self.stack.setCurrentWidget(self.scrolls[key])

    def _step(self, d: int) -> None:
        keys = [k for k, _l in SECTIONS]
        k = keys[(keys.index(self.section) + d) % len(keys)]
        self.show_section(k)
        self.nav[k].setFocus(Qt.FocusReason.TabFocusReason)

    def show_section(self, key: str) -> None:
        """Go to a tab (and build its page again, so it shows the current state)."""
        anchor = key if key in ("keys", "about", "sources") else None
        key = ALIASES.get(key, key)
        if key not in dict(SECTIONS):
            return
        self._select(key)
        self._fill(key)
        if anchor is not None:
            QTimer.singleShot(0, lambda a=anchor: self._scroll_to(a))
        self.section_changed.emit(key)

    def refresh(self) -> None:
        """Build every page again (the window was opened again, or something changed behind its back)."""
        for key, _l in SECTIONS:
            self._fill(key)

    def _scroll_to(self, anchor: str) -> None:
        w = self.anchors.get(anchor)
        try:
            if w is not None:
                self.scrolls[self.section].verticalScrollBar().setValue(max(0, w.y() - px(8)))
        except RuntimeError:
            pass

    def _fill(self, key: str) -> None:
        sc = self.scrolls[key]
        keep = sc.verticalScrollBar().value()
        body = QWidget()
        body.setObjectName("settingsBody")
        body.setStyleSheet("#settingsBody { background: transparent; }")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(px(24), px(6), px(24 - 6), px(6))
        lay.setSpacing(0)
        self.controls = {}
        rows = getattr(self, "_" + key)()
        self._ctl[key] = self.controls
        self.controls = {n: c for d in self._ctl.values() for n, c in d.items()}
        self._rows[key] = [r for r in rows if isinstance(r, Row)]
        self._items[key] = list(rows)
        for r in rows:
            lay.addWidget(r)
        lay.addStretch(1)
        self._filter_page(key)
        old = sc.takeWidget()
        if old is not None:
            old.deleteLater()
        sc.setWidget(body)
        if keep:
            def restore(bar=sc.verticalScrollBar(), v=keep):
                try:
                    bar.setValue(v)
                except RuntimeError:
                    pass
            QTimer.singleShot(0, restore)

    def first_focus(self) -> QWidget:
        return self.nav[self.section]

    # ---- search (review U-28) ------------------------------------------------------------------------
    def query(self) -> str:
        return _norm(self.search.edit.text())

    @staticmethod
    def _row_text(r: Row) -> str:
        parts = [r.accessibleName()]
        if r.label is not None:
            parts.append(r.label.text())
        if r.hint is not None:
            parts.append(r.hint.text())
        for c in r.controls:
            t = getattr(c, "text", None)
            if callable(t):
                try:
                    parts.append(str(t()))
                except (TypeError, RuntimeError):
                    pass
            parts.append(c.accessibleName())
        return _norm(" ".join(p for p in parts if p))

    def matches(self, key: str) -> list[Row]:
        """The rows of a tab that the search finds (every row when the search is empty)."""
        q = self.query()
        rows = self._rows.get(key, [])
        if not q:
            return list(rows)
        words = q.split()
        return [r for r in rows if all(w in self._row_text(r) for w in words)]

    def _filter_page(self, key: str) -> None:
        q = self.query()
        found = set(map(id, self.matches(key)))
        items = self._items.get(key, [])
        for i, w in enumerate(items):
            if not q:
                w.setVisible(True)
            elif isinstance(w, Row):
                w.setVisible(id(w) in found)
            elif w.property("settings_group"):                     # a title stays while a row under it is found
                after = []
                for x in items[i + 1:]:
                    if x.property("settings_group"):
                        break
                    after.append(x)
                w.setVisible(any(isinstance(x, Row) and id(x) in found for x in after))
            else:
                w.setVisible(False)
        self.nav[key].set_dim(bool(q) and not found)

    def _search_changed(self, _text: str = "") -> None:
        q = self.query()
        counts = {}
        for key, _l in SECTIONS:
            self._filter_page(key)
            counts[key] = len(self.matches(key)) if q else 0
        if q and not counts.get(self.section):
            first = next((k for k, _l in SECTIONS if counts[k]), None)
            if first is not None:
                self._select(first)
                self.section_changed.emit(first)
        self._rest_note()                          # a message still showing gives way to what the search found
        if q:
            self.scrolls[self.section].verticalScrollBar().setValue(0)

    def clear_search(self) -> bool:
        """Esc: empty the search first; True when there was something to clear."""
        if self.search.edit.text():
            self.search.edit.clear()
            return True
        return False

    def _group(self, title: str, name: str = "") -> QWidget:
        w = QWidget()
        w.setProperty("settings_group", True)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, px(18), 0, px(2))
        lay.addWidget(Text(title if title.startswith("moum player v") else tr(title), 13, 700, "MUTE"))
        if name:
            self.anchors[name] = w
        return w

    def _seg(self, name: str, options, current, on_change, disabled=None, vpad: float = 7) -> Segmented:
        s = Segmented(list(options), current, track="WELL", vpad=vpad, disabled=disabled)
        s.setAccessibleName(tr(name))
        s.changed.connect(on_change)
        self.controls[name] = s
        return s

    def _tog(self, name: str, on: bool, on_change=None, reason: str = "") -> Toggle:
        t = Toggle(on, name)
        if reason:
            t.setEnabled(False)
            t.setToolTip(reason)
        elif on_change is not None:
            t.toggled.connect(on_change)
        self.controls[name] = t
        return t

    def _btn(self, name: str, text: str, slot=None, primary: bool = False, reason: str = "") -> PillButton:
        b = pill(text, primary)
        if reason:
            b.setEnabled(False)
            b.setToolTip(reason)
        elif slot is not None:
            b.clicked.connect(slot)
        self.controls[name] = b
        return b

    def _general(self):
        w, s = self.win, self.win.settings
        from . import i18n

        tray_ok = w.tray.available()

        rows = [
            Row(tr("Language"), tr("The language of the menus, labels and messages."),
                [self._seg("Language", [("en", "English"), ("ja", "日本語")], i18n.language(),
                           _after_input(w.set_language))]),
            Row(tr("Theme"), "", [self._seg("Theme", [("light", "Light"), ("dark", "Dark")], theme.current_name(),
                                        _after_input(w.set_theme))]),
            Row(tr("Display size"), tr("Also Ctrl + / Ctrl − / Ctrl 0."),
                [self._seg("Display size", [(str(z), f"{z}%") for z in theme.ZOOM_STEPS], str(theme.zoom_pct()),
                           _after_input(lambda v: w.set_zoom(int(v))))]),
            *self._signin_rows(),
            Row(tr("Show splash screen"), tr("While the library and the moum deck database load."),
                [self._tog("Show splash screen", bool(s.get("show_splash")),
                           lambda on: w.set_setting("show_splash", bool(on)))]),
            Row(tr("Close button"), tr("Keep playing in the tray, or quit moum player."),
                [self._seg("Close button", [("tray", "Keep playing in tray"), ("quit", "Quit")],
                           s.get("close_action"), self._set_close_action,
                           disabled=None if tray_ok else {"tray": tr(NO_TRAY)})]),
        ]
        return rows

    def _set_close_action(self, v: str) -> None:
        self.win.set_setting("close_action", v)

    def _signin_rows(self) -> list:
        """Open at sign-in (the real state of the OS entry) and, under it, start in the tray / minimized."""
        import sys

        w = self.win
        auto = w.autostart
        if not auto.supported():
            return [Row(tr("Open at sign-in"), tr("Start moum player when you sign in."),
                        [self._tog("Open at sign-in", False, reason=tr(NO_AUTOSTART))], tip=tr(NO_AUTOSTART))]
        on = auto.is_enabled()
        hint = (tr("Start moum player when you sign in to Windows.") if sys.platform == "win32"
                else tr("Start moum player when you sign in to your Mac."))
        mini = bool(auto.is_minimized() if on else w.settings.get("start_minimized_at_signin"))
        why = "" if on else tr("Turn on Open at sign-in first.")
        return [
            Row(tr("Open at sign-in"), hint, [self._tog("Open at sign-in", on, w.set_autostart)]),
            Row(tr("Start minimized at sign-in"),
                tr("When moum player opens at sign-in, keep it in the tray (or minimized if the tray is off)."),
                [self._tog("Start minimized at sign-in", mini, w.set_autostart_minimized, reason=why)], tip=why),
        ]

    def _library(self):
        w = self.win
        from ..library.deck_link import is_under
        from ..library.player_db import path_key

        dest = w.import_dest()

        def folder_list(paths, removable: bool, tip: str, on_remove=None) -> QWidget:
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, px(4), 0, 0)
            bl.setSpacing(px(6))
            for f in paths:
                r = _FolderRow(f, removable, tip)
                if on_remove is None:
                    r.x.hide()
                else:
                    r.x.clicked.connect(lambda _c=False, f=f: on_remove(f))
                bl.addWidget(r)
                self.folder_rows.append(r)
            return box

        self.folder_rows: list[_FolderRow] = []
        # 1. where the songs are kept (one folder)
        lib_box = folder_list([dest], False, "")
        # 3. songs added before imports were copied: still played from where they are
        outside = [f for f, _k in w.music_folders() if not (is_under(f, dest) or path_key(f) == path_key(dest))]
        out_box = folder_list(outside, w.pdb.writable,
                              tr("Take this folder's songs out of the moum player library. The files are not deleted."),
                              w.remove_music_folder) if outside else None
        # 4. what moum deck scans (reference only)
        deck = [f for f in w.library_folders() if not (is_under(f, dest) or path_key(f) == path_key(dest))
                and not any(is_under(f, o) or path_key(f) == path_key(o) for o in outside)]
        deck_box = folder_list(deck, False, "") if deck else None
        from ..library.importer import LAYOUTS

        writable = w.pdb.writable
        ro = "" if writable else tr("The moum player library was saved by a newer moum player. Changes cannot be "
                                    "saved.")
        def set_layout(v):
            w.set_setting("import_layout", v)
            self.show_section("library")

        def set_grouping(v):
            w.set_setting("artist_grouping", v)
            self.show_section("library")

        grouping = choice_pill("Group artists by", [("main", tr("Main artist")), ("album_artist", tr("Album artist")),
                                                    ("tag", tr("As tagged"))], w.settings.get("artist_grouping"),
                               set_grouping)
        self.controls["Group artists by"] = grouping
        layout = choice_pill("Folder layout", [(k, tr(LAYOUT_LABELS[k])) for k in LAYOUTS], w.settings.get("import_layout"),
                             set_layout)
        self.controls["Folder layout"] = layout
        remix_name = self._remix_name_field()
        rescanning = w._rescan_job is not None
        rows = [
            Row(tr("Library folder"), tr("Where moum player keeps your songs. Every imported song is copied here."),
                [self._btn("Change library folder", tr("Change…"), w.choose_import_dest),
                 self._btn("Open library folder", tr("Open"), lambda: w._reveal(dest))],
                extra=lib_box, top=True),
            Row(tr("Folder layout"), tr("How songs are named inside the library folder, e.g. Artist / Album / "
                                    "01 Title.flac."), [layout]),
            Row(tr("Put single remixes in Artist/Remix"),
                tr("An unofficial remix that is a single (not on a remix album) is saved in the original artist's "
                   "folder, in a subfolder, e.g. Artist / Remix / Title (X Remix).mp3. Applies to songs added from "
                   "now on. The subfolder's name can be changed."),
                [remix_name, self._tog("Put single remixes in Artist/Remix", bool(w.settings.get("remix_folder")),
                                       lambda on: w.set_setting("remix_folder", bool(on)))]),
            Row(tr("Tidy single remixes"), tr("Move the single remixes already in the library folder into the "
                                              "Artist/Remix folders. You see the list first; nothing moves until you "
                                              "confirm. Songs moum deck has are moved too (while moum deck is "
                                              "closed), and moum deck follows."),
                [self._btn("Tidy single remixes", tr("Tidy single remixes…"), lambda: w.open_tidy_remixes(),
                           reason=ro)]),
        ]
        if out_box is not None:
            rows.append(Row(tr("Songs outside the library folder"),
                            tr("Added before imported songs were copied into the library folder. They are played "
                               "from where they are. Removing a folder takes its songs out of moum player; the files "
                               "are not deleted."), [], extra=out_box, top=True))
        if deck_box is not None:
            rows.append(Row(tr("moum deck folders"), tr("Folders moum deck scans, for reference. Manage them in moum deck."),
                            [], extra=deck_box, top=True))
        self.rescan_row = Row(tr("Rescan library"), w.rescan_text(),
                              [self._btn("Rescan now", tr("Rescan now"), lambda: w.rescan_library(),
                                         reason=tr("Rescanning…") if rescanning else ro)])
        rows += [
            Row(tr("Watch folders"), tr("Add new files automatically when they appear. The library folder is "
                                        "looked at about once a minute; files that went away are marked as "
                                        "missing, never deleted."),
                [self._tog("Watch folders", bool(w.settings.get("watch_folders")),
                           lambda on: w.set_setting("watch_folders", bool(on)), reason=ro)],
                tip=ro),
            self.rescan_row,
            Row(tr("File types"), tr("What Add folder imports. M4A needs ffmpeg."), [self._file_types()], top=True),
            Row(tr("Folder names not to read"),
                tr("Songs inside folders with these names are never imported and are hidden if already in the library "
                   "(default: _original, where an older converter put the file from before conversion). Files are "
                   "not touched. Currently: {names}", names=skip_folders.label(w.settings.get("skip_folder_names"), 80) if w.settings.get("skip_folder_names") else tr("none")),
                [self._btn("Folder names not to read", tr("Edit…"), w.open_skip_folders)]),
            Row(tr("Group artists by"), tr("How the Artists page lists artists. Main artist: every credited artist lists the song as their own (A feat. B, "
                                           "A & B). Album artist: by each song's album artist. As tagged: every artist "
                                           "text on its own. Only what is shown changes, never your files."),
                [grouping]),
            Row(tr("Artist name exceptions"), tr("Names that must not be split, and credits to split. One name per "
                                                 "line."),
                [self._btn("Artist name exceptions", tr("Artist name exceptions…"), w.open_artist_exceptions)]),
        ]
        return rows

    def _import(self):
        """Settings › Import: adding music (folders, files, CDs) and the purchase sources."""
        w = self.win
        ro = self._ro()
        return [
            Row(tr("Add music"), tr("Pick a folder or files to import from (or drop them on the window). They are "
                                "copied into the library folder; the originals stay where they are."),
                [self._btn("Add folder", tr("Add folder…"), lambda: w.add_folder(), primary=True, reason=ro),
                 self._btn("Add files", tr("Add files…"), lambda: w.add_files(), reason=ro)]),
            self._sources_row(ro),
            Row(tr("Show sources with no songs"), tr("Purchase sources with no songs are left out of the sidebar. "
                                                     "Turn this on to always show every source."),
                [self._tog("Show sources with no songs", bool(w.settings.get("sources_show_empty")),
                           lambda on: w.set_setting("sources_show_empty", bool(on)))]),
            *self._cd_import_rows(ro),                       # last: its own group title
        ]

    def _convert(self):
        """Settings › Convert: the defaults of Library › Convert… and ffmpeg (needed to convert, and to play M4A)."""
        w = self.win
        st = w.ffmpeg_status()
        ff_btns = []
        if st["where"] is None:
            ff_btns.append(self._btn("Install ffmpeg", tr("Install…"), w.open_ffmpeg_install, primary=True,
                                     reason="" if st["can_install"] else
                                     tr("Automatic installation is only available on Windows. "
                                        "Install ffmpeg from ffmpeg.org, then choose Locate….")))
        ff_btns.append(self._btn("Locate ffmpeg", tr("Locate…"), w.locate_ffmpeg))
        return [*self._convert_rows(self._ro()),
                Row("ffmpeg", st["text"], ff_btns, dot="ACC" if st["where"] else "WARN", tip=st.get("path") or "")]

    def _sources_row(self, ro: str) -> Row:
        """Purchase sources: add your own, rename / reorder / hide / delete (ui/sources_manager.py)."""
        from .sources_manager import SourcesManager

        self.sources_mgr = SourcesManager(self.win)
        row = Row(tr("Purchase sources"),
                  tr("Where your songs were bought: shown in the sidebar and in Edit properties. Add your own, hide the "
                     "ones you do not use. Hiding keeps each song's source; deleting asks where its songs go."),
                  [], extra=self.sources_mgr, top=True, tip=ro)
        self.anchors["sources"] = row
        return row

    def _convert_rows(self, ro: str) -> list:
        """Settings › Convert: the defaults of Library › Convert… (format, back up the originals, where)."""
        from ..library import transcode

        w, s = self.win, self.win.settings
        fmts = transcode.available_formats()
        cur = s.get("convert_format")
        if cur not in fmts:
            fmts = [cur, *fmts]

        def set_format(v):
            w.set_setting("convert_format", v)
            self.show_section("convert")

        def set_backup(on):
            w.set_setting("convert_backup", bool(on))
            self.show_section("convert")

        fmt = choice_pill("Convert format", [(k, transcode.FORMATS[k].label) for k in fmts], cur, set_format)
        self.controls["Convert format"] = fmt
        backup_dir = s.get("convert_backup_dir") or w.default_backup_dir()
        rows = [
            Row(tr("Convert: default format"), tr("The format Library › Convert… starts with: AIFF (the default), WAV, FLAC, "
                                              "Apple Lossless, MP3 or AAC."), [fmt]),
            Row(tr("Convert: back up originals"), tr("Move the old files to the backup folder (outside the library) "
                                                 "when songs are converted. Off: they go to the Recycle Bin."),
                [self._tog("Convert: back up originals", bool(s.get("convert_backup")), set_backup)]),
        ]
        if s.get("convert_backup"):
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, px(4), 0, 0)
            fr = _FolderRow(backup_dir, False, "")
            fr.x.hide()
            bl.addWidget(fr)
            rows.append(Row(tr("Backup folder"), tr("Must be outside the library folder. Each file keeps its folder "
                                                "structure inside it."),
                            [self._btn("Choose backup folder", tr("Choose…"), self._choose_backup_dir, reason=ro),
                             self._btn("Open backup folder", tr("Open"), lambda: w._reveal(backup_dir))],
                            extra=box, top=True))
        return rows

    def _choose_backup_dir(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        from ..library import convert

        w = self.win
        start = w.settings.get("convert_backup_dir") or w.default_backup_dir()
        d = QFileDialog.getExistingDirectory(self, tr("Backup folder"), start)
        if not d:
            return
        roots = convert.library_roots(w.import_dest(), [f for f, _k in w.music_folders()], w.library_folders())
        problem = convert.backup_problem(d, roots)
        if problem:
            self.say(tr(problem), "WARN")
            return
        d = os.path.normpath(d)
        w.set_setting("convert_backup_dir", "" if d == w.default_backup_dir() else d)
        self.show_section("convert")

    def _cd_import_rows(self, ro: str) -> list:
        """Settings › Import › CD import: the file format of ripped CDs (AIFF by default) and how they are read."""
        from ..library import cd_rip
        from .cd_import_window import FORMAT_LABELS, available_formats

        w, s = self.win, self.win.settings

        def set_format(v):
            w.set_setting("cd_import_format", v)
            self.show_section("import")

        fmts = available_formats()
        cur = s.get("cd_import_format")
        if cur not in fmts:
            fmts = [cur, *fmts]
        fmt = choice_pill("CD import format", [(k, FORMAT_LABELS.get(k, k.upper())) for k in fmts], cur, set_format)
        self.controls["CD import format"] = fmt
        rows = [
            self._group(tr("CD import")),
            Row(tr("Import CD"), tr("Rip an audio CD into the library folder, with the tags from MusicBrainz when the disc "
                                "is found. Opens a window; the files are named by the folder layout in Settings › Library."),
                [self._btn("Import CD", tr("Import CD…"), lambda: w.open_cd_import(), primary=True, reason=ro)]),
            Row(tr("CD import format"), tr("The file type of ripped tracks: AIFF (the default), WAV, FLAC, Apple Lossless, "
                                       "MP3 or AAC. You can also pick it in the Import CD window."), [fmt]),
        ]
        if cur in cd_rip.LOSSY:
            rows.append(Row(tr("CD import bitrate"), tr("Quality of MP3 and AAC files."),
                            [self._seg("CD import bitrate", [(str(b), f"{b} kbps") for b in cd_rip.BITRATES],
                                       str(s.get("cd_import_bitrate")), lambda v: w.set_setting("cd_import_bitrate", int(v)))]))
        rows += [
            Row(tr("CD import secure mode"), tr("Reads every part of a track twice and reads again when the two reads "
                                            "differ. Slower; helps to catch read errors."),
                [self._tog("CD import secure mode", bool(s.get("cd_import_secure")),
                           lambda on: w.set_setting("cd_import_secure", bool(on)))]),
            Row(tr("CD import eject"), tr("Eject the disc when the import is done."),
                [self._tog("CD import eject", bool(s.get("cd_import_eject")),
                           lambda on: w.set_setting("cd_import_eject", bool(on)))]),
            Row(tr("Verify with AccurateRip"), tr("Checks every ripped track against the checksums other people got from "
                                              "the same disc (AccurateRip). Needs the internet; the rip works without it."),
                [self._tog("Verify with AccurateRip", bool(s.get("cd_import_accuraterip")),
                           lambda on: w.set_setting("cd_import_accuraterip", bool(on)))]),
            Row(tr("Drive read offset (samples)"), tr("How many samples your drive's audio is shifted. AccurateRip only "
                                                  "matches when this is right; the Import CD window's Detect button "
                                                  "finds it with a disc that AccurateRip knows."),
                [self._offset_field()]),
        ]
        return rows

    def _remix_name_field(self):
        """The single-remix subfolder's name: a folder name (no path, no \\ / : * ? " < > |, at most 40 letters)."""
        from ..library import single_remix
        from .widgets import field

        w = self.win
        e = field(single_remix.dir_name(w.settings))
        e.setFixedWidth(px(150))
        e.setAccessibleName(tr("Remix folder name"))
        e.setToolTip(tr("The subfolder inside the artist's folder. Default: Remix."))
        self.controls["Remix folder name"] = e

        def commit():
            text = e.text().strip()
            name = single_remix.valid_dir_name(text)
            if not name:
                e.setText(single_remix.dir_name(w.settings))
                self.say(tr("That is not a usable folder name. Use up to {n} letters, without \\ / : * ? \" < > |.",
                            n=single_remix.MAX_DIR), "WARN")
                return
            e.setText(name)
            if name != w.settings.get("remix_folder_name"):
                w.set_setting("remix_folder_name", name)

        e.editingFinished.connect(commit)
        return e

    def _offset_field(self):
        from .cd_import_window import parse_offset
        from .widgets import field

        w = self.win
        e = field(str(int(w.settings.get("cd_import_offset") or 0)))
        e.setFixedWidth(px(96))
        e.setAccessibleName(tr("Drive read offset (samples)"))

        def commit() -> None:
            v = parse_offset(e.text())
            if v is None:
                e.setText(str(int(w.settings.get("cd_import_offset") or 0)))
                return
            if e.isModified() and (v != int(w.settings.get("cd_import_offset") or 0)
                                   or not w.settings.get("cd_import_offset_set")):
                w.set_setting("cd_import_offset", v)                # for drives without a value of their own
                w.set_setting("cd_import_offset_set", True)
            e.setModified(False)

        e.editingFinished.connect(commit)
        self.controls["Drive read offset"] = e
        return e

    def _ro(self) -> str:
        return "" if self.win.pdb.writable else tr("The moum player library was saved by a newer moum player. "
                                                   "Changes cannot be saved.")

    def _tags(self):
        """Tab Tags: on / off and defaults only (review U-2); the tools are in the Library menu."""
        w = self.win
        rows = [
            Row(tr("Library tools"), tr("Tidying, finding and tag tools are in the Library menu (and on the right-click "
                                        "menus)."), []),
            Row(tr("Check the library regularly"), tr("Looks for missing files, duplicates, garbled tags, artist name "
                                                  "variants and albums without a cover after start-up and once a day. "
                                                  "Nothing is changed.") + " " + health_check_ui.summary(
                                                      health_check_ui.last_report(w)),
                [self._btn("Check now", tr("Check now"),
                           lambda: (health_check_ui.run_check(w, manual=True), health_check_ui.open_panel(w))),
                 self._tog("Check the library regularly", bool(w.settings.get("health_check")),
                           lambda on: health_check_ui.set_enabled(w, on))]),
            Row(tr("Write changes into the music files"), tr("When you edit a song, the tags (title, artist, album, genre, "
                                                         "year, track number, cover ...) are written into the music "
                                                         "file too, so iTunes and other players show them. The moum "
                                                         "deck database is not changed."),
                [self._tog("Write changes into the music files", bool(w.settings.get("write_tags")),
                           lambda on: w.set_setting("write_tags", bool(on)))]),
        ]
        return rows

    def _online(self):
        """Tab Online: everything that talks to the internet (only when asked) - and what does not yet."""
        w = self.win
        rows = [
            Row(tr("Look up covers and tags online"), tr("Uses the iTunes Search API, Deezer and MusicBrainz / Cover Art Archive, "
                                                     "only when you press Look up. Sends the album, artist and song "
                                                     "names (and the barcode, if there is one), nothing else."),
                [self._tog("Look up covers and tags online", bool(w.settings.get("online_lookup")),
                           lambda on: w.set_setting("online_lookup", bool(on)))]),
            Row(tr("Library tools"), tr("Looking up album info and covers is in the Library menu and on an album's "
                                        "right-click menu."), []),
            Row(tr("Tick song titles by default"),
                tr("When on, changed song titles are ticked in the album info comparison, so they are replaced when you "
                   "apply. Titles you edited by hand stay unticked, unless they are empty."),
                [self._tog("Tick song titles by default", bool(w.settings.get("lookup_tick_titles")),
                           lambda on: w.set_setting("lookup_tick_titles", bool(on)))]),
            Row(tr("Tick the album name by default"),
                tr("When on, a changed album name is ticked in the album info comparison, so it is replaced when you "
                   "apply. An album name you edited by hand stays unticked, unless it is empty."),
                [self._tog("Tick the album name by default", bool(w.settings.get("lookup_tick_album")),
                           lambda on: w.set_setting("lookup_tick_album", bool(on)))]),
            *self._update_rows(),
        ]
        return rows

    def _update_rows(self) -> list:
        """Updates: a button that opens the project page on GitHub in the browser. moum player makes no update
        request of its own (the user's choice); new versions are found on that page."""
        from .. import PROJECT_URL
        from . import update_ui

        hint = tr("You are using version {v}. New versions are published on GitHub.", v=__version__)
        b = self._btn("Open GitHub", tr("Open GitHub"), lambda: update_ui.open_url(PROJECT_URL))
        b.setToolTip(PROJECT_URL)
        return [Row(tr("Updates"), hint, [b])]

    def set_rescan_progress(self, text: str) -> None:
        r = getattr(self, "rescan_row", None)
        if r is not None and r.hint is not None:
            try:
                r.hint.setText(tr("Rescanning… {progress}", progress=text))
            except RuntimeError:
                pass

    def _file_types(self) -> QWidget:
        """Settings › Library › File types: which types Add folder imports (M4A needs ffmpeg)."""
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(6))
        ff = self.win.ffmpeg_status()["where"] is not None
        on_types = set(self.win.settings.get("import_types"))
        self.type_chips: dict[str, _Chip] = {}
        for name in ("FLAC", "MP3", "M4A", "WAV", "AIFF", "OGG"):
            key = name.lower()
            on = key in on_types and (key != "m4a" or ff)
            c = _Chip(name, on)
            if key == "m4a" and not ff:
                c.setEnabled(False)
                c.setToolTip(tr("Needs ffmpeg (below)."))
            elif key == "ogg":
                c.setToolTip(tr("Click to import OGG files (Ogg Vorbis and Opus) or not. moum deck and rekordbox "
                                "cannot play them, so they are left out of those exports."))
                c.clicked.connect(lambda _c=False, k=key: self._toggle_type(k))
            else:
                c.setToolTip(tr("Click to import {kind} files or not.", kind=name))
                c.clicked.connect(lambda _c=False, k=key: self._toggle_type(k))
            self.controls["type:" + key] = c
            self.type_chips[key] = c
            lay.addWidget(c)
        return box

    def _toggle_type(self, key: str) -> None:
        cur = list(self.win.settings.get("import_types"))
        if key in cur:
            cur.remove(key)
        else:
            cur.append(key)
        self.win.set_import_types(cur)
        self.show_section("library")

    def _deck(self):
        w, s = self.win, self.win.settings
        label, dot, path = w.deck_status()
        rows = [
            Row(label, breakable(path), [self._btn("Locate deck DB", tr("Locate…"), w.choose_library_file),
                              self._btn("Refresh now", tr("Refresh now"), lambda: w.load_library(force=True))], dot=dot),
            Row(tr("Show BPM and key"), tr("From moum deck analysis. Editing happens in moum deck."),
                [self._tog("Show BPM and key", bool(s.get("show_bpm_key")),
                           lambda on: w.set_setting("show_bpm_key", bool(on)))]),
            Row(tr("Estimate missing BPM"), tr("Works out a provisional BPM for songs that have none, in the background. "
                                           "Shown fainter; moum deck's analysis is never replaced."),
                [self._tog("Estimate missing BPM", bool(s.get("analyze_bpm")),
                           lambda on: w.set_setting("analyze_bpm", bool(on)))]),
            Row(tr("Show cue points"), tr("Hot cues and loops set in moum deck, on the seek bar. Editing happens in moum deck."),
                [self._tog("Show cue points", bool(s.get("show_cues")),
                           lambda on: w.set_setting("show_cues", bool(on)))]),
            Row(tr("Show deck playlists"), tr("Listed under PLAYLISTS · FROM DECK. Read-only."),
                [self._tog("Show deck playlists", bool(s.get("show_deck_playlists")),
                           lambda on: w.set_setting("show_deck_playlists", bool(on)))]),
            Row(tr("Refresh when moum deck closes"), tr("Pick up new analysis and playlists automatically."),
                [self._tog("Refresh when moum deck closes", bool(s.get("deck_auto_refresh")),
                           lambda on: w.set_setting("deck_auto_refresh", bool(on)))]),
            self._deck_register_row(),
            *self._deck_relink_rows(),
            self._deck_plays_row(),
            self._deck_stars_row(),
            self._deck_playlists_row(),
            Row(tr("What moum player gives to moum deck (while moum deck is closed; each one can be switched off above):\n"
                   "• The folders of the songs you import\n• The new place of songs it moved\n• Plays\n• Stars\n"
                   "• The playlists you make in moum player\n"
                   "Nothing else in moum deck's database is changed."), info=True),
        ]
        return rows

    def _deck_relink_rows(self) -> list[Row]:
        """The songs moum player moved: moum deck is updated automatically when it is closed. The line shows what is
        waiting, what could not be updated, and Update locations now (only while moum deck is closed)."""
        w, s = self.win, self.win.settings
        ctl = w.deck_relink
        ctl.look()                                        # is moum deck open? (the line re-draws when that is known)
        st = ctl.status()
        if st.pending:
            label = trn("moum deck is waiting for {n} song", "moum deck is waiting for {n} songs", st.pending)
            hint = (tr("moum deck is open. The song locations are updated automatically when it is closed.")
                    if st.busy else tr("moum deck is not open. Use Update locations now to update the song locations."))
            dot = "WARN"
        else:
            label = tr("Song locations in moum deck")
            hint = tr("Songs moved in moum player are moved in moum deck too. Nothing is waiting.")
            dot = "ACC"
            if st.failed:
                hint = tr("Some songs could not be updated. Use Update locations now to try again.")
        if st.problems:
            shown = []
            from ..library.deck_relink import KNOWN_DETAILS

            for name, reason, detail in st.problems[-3:]:
                shown.append(f"{name}: {tr(reason, detail=tr(detail) if detail in KNOWN_DETAILS else detail)}")
            hint += " " + trn("{n} song could not be updated: {list}", "{n} songs could not be updated: {list}",
                              len(st.problems), list=" / ".join(shown))
        busy = st.busy is True
        reason = (tr("Close moum deck first.") if busy else "") if (st.pending or st.failed) else tr("Nothing is waiting.")
        btn = self._btn("Update moum deck now", tr("Update locations now"), lambda: w.deck_relink.kick(force=True), reason=reason)
        return [
            Row(label, hint, [btn], dot=dot),
            Row(tr("Update moum deck automatically"),
                tr("When moum player moves a song's file, moum deck's song location is updated by itself while moum "
                   "deck is closed (if it is open, as soon as it is closed)."),
                [self._tog("Update moum deck automatically", bool(s.get("deck_auto_relink")),
                           lambda on: (w.set_setting("deck_auto_relink", bool(on)), w.deck_relink.poll()))]),
        ]

    def _deck_plays_row(self) -> Row:
        """The songs moum player played go to moum deck's play history (as moum player's plays) while moum deck is
        closed; the line says how many wait."""
        w, s = self.win, self.win.settings
        ctl = w.deck_outbox
        n = sum(1 for c in ctl.waiting() if c.kind == "play")
        if ctl.inbox:                                   # moum deck 5 takes them in itself, also while it runs (D-4)
            hint = tr("Songs you listen to in moum player are added to moum deck's play history, marked as played in "
                      "moum player. moum deck takes them in while it is open, or the next time it opens.")
        else:
            hint = tr("Songs you listen to in moum player are added to moum deck's play history, marked as played in "
                      "moum player, while moum deck is closed.")
        dot = None
        if n and s.get("deck_send_plays"):
            hint += " " + (trn("{n} play waits to be handed to moum deck.", "{n} plays wait to be handed to moum deck.", n)
                           if ctl.inbox else
                           trn("{n} play waits until moum deck is closed.", "{n} plays wait until moum deck is closed.", n))
            dot = "WARN" if ctl.problem else None
        if ctl.problem:
            from ..library.deck_outbox import KNOWN_DETAILS

            detail = tr(ctl.problem) if ctl.problem in KNOWN_DETAILS else ctl.problem
            if ctl.retrying:
                hint += " " + tr("Could not be added just now ({detail}). moum player tries again in a while.",
                                 detail=detail)
            else:
                hint += " " + tr("Could not be added: {detail}", detail=detail)
        if "play" in ctl.cannot:
            hint += " " + tr("Plays are not kept for moum deck meanwhile. After moum deck has been opened, moum player "
                             "checks again; with an updated moum deck they are kept again.")
        return Row(tr("Add plays to moum deck's play history"), hint,
                   [self._tog("Add plays to moum deck's play history", bool(s.get("deck_send_plays")),
                              lambda on: (w.set_setting("deck_send_plays", bool(on)), w.deck_outbox.poll()))], dot=dot)

    def _deck_stars_row(self) -> Row:
        """Stars given in moum player go to moum deck while moum deck is closed; the line says how many wait."""
        w, s = self.win, self.win.settings
        ctl = w.deck_outbox
        waiting = ctl.waiting(("rating",))
        if ctl.inbox:                                   # moum deck 5 (D-4)
            from ..library.deck_outbox import sent_id

            n = sum(1 for c in waiting if not sent_id(c))
            hint = tr("Stars you give in moum player become moum deck's stars too. moum deck takes them in while it is "
                      "open, or the next time it opens. If the stars were changed in moum deck later, moum deck's stay.")
        else:
            n = len(waiting)
            hint = tr("Stars you give in moum player become moum deck's stars too, while moum deck is closed. If the "
                      "stars were changed in moum deck later, moum deck's stay.")
        if n and s.get("deck_send_ratings"):
            hint += " " + (trn("{n} song's stars wait to be handed to moum deck.",
                               "{n} songs' stars wait to be handed to moum deck.", n) if ctl.inbox else
                           trn("{n} song's stars wait until moum deck is closed.",
                               "{n} songs' stars wait until moum deck is closed.", n))
        if ctl.inbox and ctl.sent_waiting and s.get("deck_send_ratings"):
            hint += " " + trn("{n} song's stars wait for moum deck to take them in.",
                              "{n} songs' stars wait for moum deck to take them in.", ctl.sent_waiting)
        return Row(tr("Give stars to moum deck too"), hint,
                   [self._tog("Give stars to moum deck too", bool(s.get("deck_send_ratings")),
                              lambda on: (w.set_setting("deck_send_ratings", bool(on)),
                                          on and w._apply_song_stats(w.cache.tracks), w.deck_outbox.poll()))])

    def _deck_playlists_row(self) -> Row:
        """The playlists made in moum player go to moum deck 5 (read-only there); moum deck's own are not changed."""
        w, s = self.win, self.win.settings
        hint = tr("Playlists you make in moum player appear in moum deck 5 too (read-only there). moum deck's own "
                  "playlists are never changed. Needs moum deck 5; with an older moum deck they stay here.")
        return Row(tr("Send my playlists to moum deck"), hint,
                   [self._tog("Send my playlists to moum deck", bool(s.get("deck_send_playlists")),
                              lambda on: (w.set_setting("deck_send_playlists", bool(on)),
                                          on and w.requeue_player_playlists(), w.deck_outbox.poll()))])

    def _deck_register_row(self) -> Row:
        w, s = self.win, self.win.settings
        pending = w.deck_pending()
        hint = tr("Adds the folders of imported songs to moum deck's library sources, so moum deck scans them and "
                  "shows the songs too.")
        controls = []
        if pending and s.get("deck_register"):
            hint += " " + trn("{n} folder waits to be added (moum deck was busy or not found).",
                              "{n} folders wait to be added (moum deck was busy or not found).", len(pending))
            controls.append(self._btn("Retry now", tr("Retry now"), lambda: w.retry_deck_pending(force=True)))
        controls.append(self._tog("Add imported folders to moum deck", bool(s.get("deck_register")),
                                  lambda on: w.set_setting("deck_register", bool(on))))
        return Row(tr("Add imported folders to moum deck"), hint, controls)

    def _playback(self):
        w, s = self.win, self.win.settings
        lbl = w.current_device_label()
        dev = pill(lbl if lbl == w.device_labels()[0] else lbl.split(" (Windows")[0].split(" (MME")[0], False)
        dev.glyph, dev.glyph_size, dev.gap = "device", 14, 6
        dev.max_w = 260
        dev.setToolTip(tr("Choose where the sound goes."))
        dev.clicked.connect(lambda: w._device_menu(dev))
        self.controls["Output device"] = dev
        xf = _ValueSlider(int(s.get("crossfade_sec")), 12, lambda v: tr("{n} s", n=v) if v else tr("Off"))
        xf.setAccessibleName(tr("Crossfade"))
        xs = xf.slider
        xs.valueChanged.connect(lambda v: None if xs.isSliderDown() else w.set_setting("crossfade_sec", int(v)))
        xs.sliderReleased.connect(lambda: w.set_setting("crossfade_sec", int(xs.value())))
        self.controls["Crossfade"] = xf
        ex_state, ex_dev = w.exclusive_state()
        sep = "" if i18n.language() == "ja" else " "
        ex_hint = tr("Bypass the Windows mixer. Bit-perfect only at full volume with levelling and crossfade off. "
                     "Other apps are muted. Needs a WASAPI device; when it cannot be opened, shared mode is used.")
        if ex_state == "no_wasapi":
            ex_hint += sep + tr("The chosen output has no WASAPI device, so shared mode is used. Pick a WASAPI device.")
        elif ex_state == "fallback":
            ex_hint += sep + tr("Could not be opened exclusively on {device}; shared mode is in use.", device=ex_dev)
        if ex_state == "unsupported":
            ex_tog = self._tog("Exclusive mode", False, reason=tr("Exclusive mode is available on Windows only."))
        else:
            ex_tog = self._tog("Exclusive mode", bool(s.get("exclusive_mode")),
                               lambda on: w.set_setting("exclusive_mode", bool(on)))
        rows = [
            Row(tr("Output device"), "", [dev]),
            Row(tr("Exclusive mode"), ex_hint, [ex_tog]),
            Row(tr("Gapless playback"), tr("No silence between tracks on the same album."),
                [self._tog("Gapless playback", bool(s.get("gapless")),
                           lambda on: w.set_setting("gapless", bool(on)))]),
            Row(tr("Crossfade"), tr("Overlaps songs that are not consecutive tracks of one album; those stay "
                                    "gapless. Next and Previous cut at once."), [xf]),
            Row(tr("Volume levelling"), tr("Evens out loudness with ReplayGain tags, or moum deck auto gain when "
                                           "present. Applies at once; the gain is in the tooltip of the playing song."),
                [self._seg("Volume levelling", [("off", "Off"), ("track", "Track"), ("album", "Album")],
                           s.get("volume_levelling"), lambda v: w.set_setting("volume_levelling", v))]),
            Row(tr("Resume where I left off"), tr("Reopen with the same song, position and queue."),
                [self._tog("Resume where I left off", bool(s.get("resume")),
                           lambda on: w.set_setting("resume", bool(on)))]),
        ]
        return rows

    def _export(self):
        w, st = self.win, self.win.settings
        dest = self._seg("Default destination", [("usb", "USB drive"), ("hdd", "External drive"), ("folder", "Folder")],
                         st.get("export_default_dest"), lambda v: w.set_setting("export_default_dest", v))
        purpose = self._seg("Default purpose", [("dj", "DJ USB"), ("backup", "Backup"), ("pc", "Another PC")],
                            st.get("export_default_purpose"), lambda v: w.set_setting("export_default_purpose", v))
        rows = [
            Row(tr("Default destination"), tr("Export library opens with this destination selected. You can still "
                                              "choose another one for each export."), [dest]),
            Row(tr("Default purpose"), tr("DJ USB lays the songs out the way moum deck reads a USB. Backup copies "
                                          "everything with your folders and the library database. Another PC "
                                          "does the same; the paths inside the database are this PC's. You can "
                                          "still change it for each export."), [purpose]),
            Row(tr("Verify files after copying"), tr("Reads every copied file back from the drive, past Windows' file cache "
                                                     "when the drive allows it, and compares it with the original "
                                                     "(size and checksum). A file that differs is copied again "
                                                     "once. This makes exports slower."),
                [self._tog("Verify files after copying", bool(st.get("export_verify")),
                           lambda on: w.set_setting("export_verify", bool(on)))]),
            Row(tr("Eject when finished"), tr("USB and external drives only."),
                [self._tog("Eject when finished", bool(st.get("export_eject")),
                           lambda on: w.set_setting("export_eject", bool(on)))]),
            Row(tr("Export library"), tr("Export to a USB drive or folder, to this PC's moum deck, rekordbox or Traktor."),
                [self._btn("Export now", tr("Export now…"), w.open_export, primary=True)]),
        ]
        return rows

    def _advanced(self):
        """Tab Advanced: the keyboard list and About (licences, version)."""
        w = self.win
        grid = QWidget()
        g = QGridLayout(grid)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(px(32))
        g.setVerticalSpacing(px(4))
        for i, (a, k) in enumerate(shortcut_rows(getattr(w, "actions_by_name", None))):
            g.addWidget(_KeyItem(a, k), i // 2, i % 2)
        keys = Row(extra=grid)
        keys.layout().setContentsMargins(0, px(8), 0, px(16))
        keys.paintEvent = lambda e: None
        keys.setAccessibleName(tr("Keyboard shortcuts"))
        return [
            self._group(tr_heading("Keyboard"), "keys"), keys,
            self._group(f"moum player v{__version__}", "about"),
            Row(tr("Licences"), tr("moum player is free software under the GNU GPL, version 3 or later."),
                [self._btn("Third-party notices", tr("Third-party notices"), w.open_notices)]),
        ]
    # ---- helpers for tests ----------------------------------------------------------------------------
    def row(self, label: str) -> Row | None:
        return next((r for r in self.rows if r.label is not None and r.label.text() == label), None)
