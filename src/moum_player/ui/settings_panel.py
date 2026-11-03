"""Settings (README "設定"): 1040 x 720, --ground, radius 28, padding 16, grid 220 | 1fr, gap 16.

Left: --tile nav (radius 22, padding 18/10) with the two-line 22 px heading "Settings / moum player" and
General / Library / moum deck / Playback / Export / Shortcuts / About (selected = --paper + 700).
Right: two-line 30 px heading + Done (ink pill), then the --paper body (radius 22, padding 8/24) with
rows: label 15/700 + hint 13/500 --mute on the left, the control on the right, a 1 px --raised rule.

Everything applies at once and is saved at once (MainWindow.set_setting & co.). What moum player
cannot do yet is shown but disabled, with the reason as the tooltip (request §3)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from .. import __version__
from . import theme
from .i18n import tr, tr_heading
from .shell import NavRow
from .theme import px, pxf, qc
from .widgets import (Dot, Heading, PillButton, Segmented, Slider, Text, Tile, Toggle, _Button, _Glyph, elide,
                      painter, text_width)

SECTIONS = (("general", "General"), ("library", "Library"), ("deck", "moum deck"), ("playback", "Playback"),
            ("export", "Export"), ("keys", "Shortcuts"), ("about", "About"))

KEYS = (("Play / pause", "Space"), ("Seek 5 s", "← →"), ("Select", "↑ ↓"), ("Play selected", "Enter"),
        ("Search", "Ctrl F"), ("Edit properties", "Ctrl I"), ("Export library", "Ctrl E"), ("Settings", "Ctrl ,"),
        ("Mini player", "Ctrl M"), ("Views", "Ctrl 1–4"), ("Queue", "Ctrl Q"), ("Dark mode", "Ctrl D"),
        ("Display size", "Ctrl + / − / 0"), ("Next / previous", "Ctrl → / ←"), ("Shuffle", "Ctrl S"),
        ("Volume", "Ctrl ↑ ↓"), ("Keyboard shortcuts", "F1"), ("Menus", "Alt / F10"))

LATER = "Not available yet: this comes in a later stage of moum player."
LATER_TRAY = "Not available yet: the tray icon comes in a later stage of moum player."
LATER_FOLDERS = "Not available yet: moum player reads its library from moum deck for now."
EXPORT_SOON = "Coming soon: Export library is still being designed. These settings are a preview."
OFFLINE = "moum player does not go online yet. Checking for updates comes in a later version."


def _wrap(text: str, size: float = 13, weight: int = 500, color: str = "MUTE", line: float = 1.45) -> QLabel:
    """Wrapped text; `line` = the CSS line-height (the extra leading is split above / below)."""
    lab = QLabel(text)
    extra = max(0, int(round((pxf(size) * line - QFontMetricsF(theme.font(size, weight)).height()) / 2)))
    lab.setContentsMargins(0, extra, 0, extra)
    lab.setWordWrap(True)
    lab.setFont(theme.font(size, weight))
    lab.setStyleSheet(f"color: {theme.PALETTES[theme.current_name()][color]}; background: transparent;")
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return lab


def pill(text: str, primary: bool = False, h: float = 38, pad: float = 18, size: float = 13) -> PillButton:
    b = PillButton(text, h, (pad, pad), "INK" if primary else "RAISED", "PAPER" if primary else "INK",
                   hover="bright" if primary else "WELL", size=size, weight=700)
    b.setAccessibleName(text)
    return b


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
        self.setAccessibleName("Remove")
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
        self.action, self.key = action, key
        self.setFixedHeight(px(40))
        self.setAccessibleName(f"{action}: {key}")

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
        self.setAccessibleName(f"{text}: {'on' if on else 'off'}")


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


class SettingsPanel(QWidget):
    """The Settings dialog body. `win` is the MainWindow (reads state, applies changes)."""

    done = Signal()
    section_changed = Signal(str)

    def __init__(self, win, section: str = "general", parent=None):
        super().__init__(parent)
        self.win = win
        self.section = section if section in dict(SECTIONS) else "general"
        self.setMinimumSize(px(760), px(420))
        self.setAccessibleName("Settings")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(px(16), px(16), px(16), px(16))
        outer.setSpacing(px(16))

        nav = Tile("TILE", 22)
        nav.setFixedWidth(px(220))
        nl = QVBoxLayout(nav)
        nl.setContentsMargins(px(10), px(18), px(10), px(18))
        nl.setSpacing(px(2))
        head = Heading("Settings", "moum player", 22, 1.0, -0.02)
        hw = QWidget()
        hl = QHBoxLayout(hw)
        hl.setContentsMargins(px(10), 0, px(10), px(16))
        hl.addWidget(head)
        nl.addWidget(hw)
        self.nav: dict[str, NavRow] = {}
        for key, label in SECTIONS:
            r = NavRow(label, "", 9)
            r.clicked.connect(lambda _c=False, k=key: self.show_section(k))
            nl.addWidget(r)
            self.nav[key] = r
        nl.addStretch(1)
        outer.addWidget(nav)

        right = QVBoxLayout()
        right.setSpacing(px(14))
        top = QHBoxLayout()
        top.setContentsMargins(px(6), px(8), px(6), 0)
        self.heading = Heading("", "", 30, 1.02, -0.025)
        top.addWidget(self.heading, 1, Qt.AlignmentFlag.AlignTop)
        self.done_btn = PillButton("Done", 40, (20, 20), "INK", "PAPER", hover="bright", size=14, weight=700)
        self.done_btn.setAccessibleName("Done")
        self.done_btn.clicked.connect(self.done)
        top.addWidget(self.done_btn, 0, Qt.AlignmentFlag.AlignTop)
        right.addLayout(top)
        self.body_tile = Tile("PAPER", 22)
        bl = QVBoxLayout(self.body_tile)
        bl.setContentsMargins(px(24), px(8), px(24 - 6), px(8))
        self.scroll = QScrollArea()
        self.scroll.setObjectName("bare")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        bl.addWidget(self.scroll)
        right.addWidget(self.body_tile, 1)
        outer.addLayout(right, 1)
        self.rows: list[Row] = []
        self.controls: dict[str, QWidget] = {}
        self.show_section(self.section)

    def sizeHint(self):
        return QSize(px(1040), px(720))

    # ---- sections ------------------------------------------------------------------------------------
    def show_section(self, key: str) -> None:
        if key not in dict(SECTIONS):
            return
        self.section = key
        for k, r in self.nav.items():
            r.set_selected(k == key)
        self.controls = {}
        body = QWidget()
        body.setObjectName("settingsBody")
        body.setStyleSheet("#settingsBody { background: transparent; }")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, px(6), 0)
        lay.setSpacing(0)
        title, sub, rows = getattr(self, "_" + key)()
        self.heading.set_lines(title, sub)
        self.rows = rows
        for r in rows:
            lay.addWidget(r)
        lay.addStretch(1)
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self.scroll.setWidget(body)
        self.section_changed.emit(key)

    def first_focus(self) -> QWidget:
        return self.nav[self.section]

    def _seg(self, name: str, options, current, on_change, disabled=None, vpad: float = 7) -> Segmented:
        s = Segmented(list(options), current, track="WELL", vpad=vpad, disabled=disabled)
        s.setAccessibleName(name)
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

        rows = [
            Row("Language", tr("Descriptions and messages. Labels stay in English."),
                [self._seg("Language", [("en", "English"), ("ja", "日本語")], i18n.language(), w.set_language)]),
            Row("Theme", "", [self._seg("Theme", [("light", "Light"), ("dark", "Dark")], theme.current_name(),
                                        w.set_theme)]),
            Row("Display size", tr("Also Ctrl + / Ctrl − / Ctrl 0."),
                [self._seg("Display size", [(str(z), f"{z}%") for z in theme.ZOOM_STEPS], str(theme.zoom_pct()),
                           lambda v: w.set_zoom(int(v)))]),
            Row("Open at sign-in", tr("Start moum player when you sign in to Windows."),
                [self._tog("Open at sign-in", False, reason=tr(LATER))], tip=tr(LATER)),
            Row("Show splash screen", tr("While the library and the moum deck database load."),
                [self._tog("Show splash screen", bool(s.get("show_splash")),
                           lambda on: w.set_setting("show_splash", bool(on)))]),
            Row("Close button", tr("Keep playing in the tray, or quit moum player."),
                [self._seg("Close button", [("tray", "Keep playing in tray"), ("quit", "Quit")], "quit",
                           lambda v: w.set_setting("close_action", v), disabled={"tray": tr(LATER_TRAY)})]),
        ]
        return "General", tr_heading("Language, look and startup"), rows

    def _library(self):
        w = self.win
        folders = QWidget()
        fl = QVBoxLayout(folders)
        fl.setContentsMargins(0, px(4), 0, 0)
        fl.setSpacing(px(6))
        for f in w.library_folders():
            fl.addWidget(_FolderRow(f, False, tr(LATER_FOLDERS)))
        n = len(w.cache.tracks)
        st = w.ffmpeg_status()
        ff_btns = []
        if st["where"] is None:
            ff_btns.append(self._btn("Install ffmpeg", "Install…", w.open_ffmpeg_install, primary=True,
                                     reason="" if st["can_install"] else
                                     tr("Automatic installation is only available on Windows. "
                                        "Install ffmpeg from ffmpeg.org, then choose Locate….")))
        ff_btns.append(self._btn("Locate ffmpeg", "Locate…", w.locate_ffmpeg))
        rows = [
            Row("Music folders", tr("moum player reads the songs moum deck knows for now. Folders of your library:"),
                [self._btn("Add folder", "Add folder…", primary=True, reason=tr(LATER_FOLDERS))], extra=folders,
                top=True),
            Row("Watch folders", tr("Add new files automatically when they appear."),
                [self._tog("Watch folders", False, reason=tr(LATER_FOLDERS))], tip=tr(LATER_FOLDERS)),
            Row("Rescan library", tr("Last read from moum deck {when} · {n} files.", when=w.last_read_text(),
                                     n=f"{n:,}"),
                [self._btn("Rescan now", "Rescan now", reason=tr(LATER_FOLDERS))]),
            Row("File types", "", [self._file_types()]),
            Row("ffmpeg", st["text"], ff_btns, dot="ACC" if st["where"] else "WARN", tip=st.get("path") or ""),
        ]
        return "Library", tr_heading("Music folders and file types"), rows

    def _file_types(self) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(6))
        ff = self.win.ffmpeg_status()["where"] is not None
        reason = tr("moum player plays these types. Choosing types comes in a later stage.")
        for name, on in (("FLAC", True), ("MP3", True), ("M4A", ff), ("WAV", True), ("AIFF", True), ("OGG", False)):
            c = _Chip(name, on)               # shown as they are (not faded), but not a control yet
            c.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            c.setCursor(Qt.CursorShape.ArrowCursor)
            c.setToolTip(reason)
            lay.addWidget(c)
        box.setToolTip(reason)
        return box

    def _deck(self):
        w, s = self.win, self.win.settings
        label, dot, path = w.deck_status()
        rows = [
            Row(label, path, [self._btn("Locate deck DB", "Locate…", w.choose_library_file),
                              self._btn("Refresh now", "Refresh now", lambda: w.load_library(force=True))], dot=dot),
            Row("Show BPM and key", tr("From moum deck analysis. Editing happens in moum deck."),
                [self._tog("Show BPM and key", bool(s.get("show_bpm_key")),
                           lambda on: w.set_setting("show_bpm_key", bool(on)))]),
            Row("Show deck playlists", tr("Listed under PLAYLISTS · FROM DECK. Read-only."),
                [self._tog("Show deck playlists", bool(s.get("show_deck_playlists")),
                           lambda on: w.set_setting("show_deck_playlists", bool(on)))]),
            Row("Refresh when moum deck closes", tr("Pick up new analysis and playlists automatically."),
                [self._tog("Refresh when moum deck closes", bool(s.get("deck_auto_refresh")),
                           lambda on: w.set_setting("deck_auto_refresh", bool(on)))]),
            Row(tr("moum player never writes to the moum deck database."), info=True),
        ]
        return "moum deck", tr_heading("Read-only link to the deck library"), rows

    def _playback(self):
        w, s = self.win, self.win.settings
        lbl = w.current_device_label()
        dev = pill(lbl if lbl == "System default" else lbl.split(" (Windows")[0].split(" (MME")[0], False)
        dev.glyph, dev.glyph_size, dev.gap = "device", 14, 6
        dev.max_w = 260
        dev.setToolTip(tr("Choose where the sound goes."))
        dev.clicked.connect(lambda: w._device_menu(dev))
        self.controls["Output device"] = dev
        xf = _ValueSlider(0, 12, lambda v: f"{v} s" if v else "Off")
        xf.setEnabled(False)
        xf.setToolTip(tr(LATER))
        self.controls["Crossfade"] = xf
        rows = [
            Row("Output device", "", [dev]),
            Row("Exclusive mode", tr("Bypass the Windows mixer for bit-perfect output. Other apps are muted."),
                [self._tog("Exclusive mode", False, reason=tr(LATER))], tip=tr(LATER)),
            Row("Gapless playback", tr("No silence between tracks on the same album."),
                [self._tog("Gapless playback", bool(s.get("gapless")),
                           lambda on: w.set_setting("gapless", bool(on)))]),
            Row("Crossfade", tr("Between songs that are not on the same album."), [xf], tip=tr(LATER)),
            Row("Volume levelling", tr("Uses ReplayGain tags, or moum deck auto gain when present."),
                [self._seg("Volume levelling", [("off", "Off"), ("track", "Track"), ("album", "Album")], "off",
                           lambda v: None, disabled={"track": tr(LATER), "album": tr(LATER)})]),
            Row("Resume where I left off", tr("Reopen with the same song, position and queue."),
                [self._tog("Resume where I left off", bool(s.get("resume")),
                           lambda on: w.set_setting("resume", bool(on)))]),
        ]
        return "Playback", tr_heading("Output and playback behaviour"), rows

    def _export(self):
        w = self.win
        soon = tr(EXPORT_SOON)
        dest = self._seg("Default destination", [("usb", "USB drive"), ("hdd", "External drive"), ("folder", "Folder")],
                         "usb", lambda v: None)
        purpose = self._seg("Default purpose", [("dj", "DJ USB"), ("backup", "Backup"), ("pc", "Another PC")], "dj",
                            lambda v: None)
        for c in (dest, purpose):
            c.setEnabled(False)
            c.setToolTip(soon)
        rows = [
            Row("Default destination", "", [dest], tip=soon),
            Row("Default purpose", "", [purpose], tip=soon),
            Row("Verify files after copying", "", [self._tog("Verify files after copying", True, reason=soon)], tip=soon),
            Row("Eject when finished", tr("USB and external drives only."),
                [self._tog("Eject when finished", True, reason=soon)], tip=soon),
            Row("Export library", tr("Coming soon. Opens a preview of the export screens."),
                [self._btn("Export now", "Export now…", w.open_export, primary=True)]),
        ]
        return "Export", tr_heading("Defaults for Export library"), rows

    def _keys(self):
        grid = QWidget()
        g = QGridLayout(grid)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(px(32))
        g.setVerticalSpacing(px(4))
        for i, (a, k) in enumerate(KEYS):
            g.addWidget(_KeyItem(a, k), i // 2, i % 2)
        row = Row(extra=grid)
        row.layout().setContentsMargins(0, px(8), 0, px(16))
        row.paintEvent = lambda e: None
        return "Shortcuts", tr_heading("Keyboard"), [row]

    def _about(self):
        w = self.win
        rows = [
            Row("Check for updates", tr("Once a day."), [self._tog("Check for updates", False, reason=tr(OFFLINE))],
                tip=tr(OFFLINE)),
            Row("Updates", tr("You are using version {v}.", v=__version__),
                [self._btn("Check now", "Check now", reason=tr(OFFLINE))]),
            Row("Licences", tr("moum player is free software under the GNU GPL, version 3 or later."),
                [self._btn("Third-party notices", "Third-party notices", w.open_notices)]),
        ]
        return "moum player", f"v{__version__}", rows

    # ---- helpers for tests ----------------------------------------------------------------------------
    def row(self, label: str) -> Row | None:
        return next((r for r in self.rows if r.label is not None and r.label.text() == label), None)
