"""Hardware media keys (play/pause, next, previous, stop).

Order of attempts (docs/P0_PROPOSAL.md section 5):
  1. SMTC (System Media Transport Controls) via the optional `winrt` packages. Shows up in the
     Windows media overlay. UNVERIFIED for an unpackaged desktop app - it may not receive keys.
  2. RegisterHotKey for VK_MEDIA_* with a Qt native event filter on the GUI thread.
     Simple and reliable, but the keys are taken exclusively: another app that already owns them
     makes registration fail (reported through `status`), and other players stop seeing them.

Everything OS specific stays in this file. On non-Windows `start()` reports "unsupported".
"""
from __future__ import annotations

import logging
import sys
from collections import deque
from typing import Callable

logger = logging.getLogger(__name__)

VK_MEDIA_NEXT_TRACK, VK_MEDIA_PREV_TRACK, VK_MEDIA_STOP, VK_MEDIA_PLAY_PAUSE = 0xB0, 0xB1, 0xB2, 0xB3
WM_HOTKEY = 0x0312
HOTKEYS = {  # hotkey id -> (virtual key, action)
    0x6D01: (VK_MEDIA_PLAY_PAUSE, "toggle"),
    0x6D02: (VK_MEDIA_NEXT_TRACK, "next"),
    0x6D03: (VK_MEDIA_PREV_TRACK, "previous"),
    0x6D04: (VK_MEDIA_STOP, "stop"),
}


class HotkeyApi:
    """Thin wrapper over user32 so tests can substitute a fake."""

    def register(self, hotkey_id: int, vk: int) -> bool:
        import ctypes
        return bool(ctypes.windll.user32.RegisterHotKey(None, hotkey_id, 0, vk))

    def unregister(self, hotkey_id: int) -> None:
        import ctypes
        ctypes.windll.user32.UnregisterHotKey(None, hotkey_id)


class MediaKeys:
    """`on_action(name)` is called on the GUI thread with toggle / next / previous / stop."""

    def __init__(self, on_action: Callable[[str], None], api: HotkeyApi | None = None, backend: str = "auto"):
        self.on_action = on_action
        self.api = api or HotkeyApi()
        self.backend = backend       # auto | smtc | hotkey
        self.status = "stopped"      # stopped | smtc | hotkey | partial | unsupported | failed
        self.registered: list[int] = []
        self._filter = None
        self._smtc = None
        self._pending: deque = deque()

    def poll(self) -> None:
        """GUI-thread tick: deliver SMTC button presses queued by the winrt thread."""
        while self._pending:
            self.on_action(self._pending.popleft())

    # ---- lifecycle ------------------------------------------------------------------------
    def start(self) -> str:
        if sys.platform != "win32" and type(self.api) is HotkeyApi:
            self.status = "unsupported"
            return self.status
        if self.backend in ("auto", "smtc") and self._start_smtc():
            self.status = "smtc"
            return self.status
        if self.backend == "smtc":
            self.status = "failed"
            return self.status
        return self._start_hotkeys()

    def stop(self) -> None:
        for hid in self.registered:
            try:
                self.api.unregister(hid)
            except Exception:  # noqa: BLE001
                pass
        self.registered = []
        if self._filter is not None:
            try:
                from PySide6.QtCore import QCoreApplication
                app = QCoreApplication.instance()
                if app is not None:
                    app.removeNativeEventFilter(self._filter)
            except Exception:  # noqa: BLE001
                pass
            self._filter = None
        self._smtc = None
        self.status = "stopped"

    # ---- RegisterHotKey --------------------------------------------------------------------
    def _start_hotkeys(self) -> str:
        for hid, (vk, _action) in HOTKEYS.items():
            try:
                if self.api.register(hid, vk):
                    self.registered.append(hid)
            except Exception:  # noqa: BLE001
                logger.debug("RegisterHotKey failed", exc_info=True)
        if not self.registered:
            self.status = "failed"
            return self.status
        self._install_filter()
        self.status = "hotkey" if len(self.registered) == len(HOTKEYS) else "partial"
        return self.status

    def _install_filter(self) -> None:
        try:
            from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication
        except Exception:  # noqa: BLE001
            return
        owner = self

        class _Filter(QAbstractNativeEventFilter):
            def nativeEventFilter(self, event_type, message):
                action = owner.handle_native_message(event_type, message)
                return (action is not None), 0

        app = QCoreApplication.instance()
        if app is not None:
            self._filter = _Filter()
            app.installNativeEventFilter(self._filter)

    def handle_native_message(self, event_type, message) -> str | None:
        """Decode a Windows MSG pointer; dispatch if it is one of our hotkeys."""
        if bytes(event_type) not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            return None
        try:
            import ctypes
            from ctypes import wintypes

            class MSG(ctypes.Structure):
                _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT), ("wParam", wintypes.WPARAM),
                            ("lParam", wintypes.LPARAM), ("time", wintypes.DWORD), ("pt", wintypes.POINT)]

            msg = MSG.from_address(int(message))
        except Exception:  # noqa: BLE001
            return None
        return self.dispatch(msg.message, msg.wParam)

    def dispatch(self, message: int, wparam: int) -> str | None:
        if message != WM_HOTKEY or wparam not in HOTKEYS or wparam not in self.registered:
            return None
        action = HOTKEYS[wparam][1]
        self.on_action(action)
        return action

    # ---- SMTC (optional, unverified) --------------------------------------------------------
    def _start_smtc(self) -> bool:
        try:
            from winrt.windows.media import SystemMediaTransportControlsButton as Button
            from winrt.windows.media.playback import MediaPlayer
        except Exception:  # noqa: BLE001 - winrt not installed / not Windows
            return False
        try:
            player = MediaPlayer()
            player.command_manager.is_enabled = False
            smtc = player.system_media_transport_controls
            smtc.is_enabled = True
            smtc.is_play_enabled = smtc.is_pause_enabled = True
            smtc.is_next_enabled = smtc.is_previous_enabled = smtc.is_stop_enabled = True
            names = {Button.PLAY: "toggle", Button.PAUSE: "toggle", Button.NEXT: "next",
                     Button.PREVIOUS: "previous", Button.STOP: "stop"}

            def pressed(sender, args):  # winrt thread: only queue; poll() runs on the GUI thread
                action = names.get(args.button)
                if action:
                    self._pending.append(action)

            smtc.add_button_pressed(pressed)
            self._smtc = (player, smtc)
            return True
        except Exception:  # noqa: BLE001
            logger.debug("SMTC init failed", exc_info=True)
            return False
