# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A key from any app that opens the small ask window of Anka Desktop.

Off by default, and only while Anka Desktop runs. The key is chosen by the user and stored in a
file of their settings folder. Checking a key registers it for a moment and takes it back at once;
a key another app holds is said to be taken. No accessibility right is asked for: the system
calls used here (RegisterEventHotKey on macOS, RegisterHotKey on Windows) need none. Linux has no
such call here: the user binds `anka desktop --ask` in the desktop's own settings instead.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import json
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Protocol, Tuple

from anka.cli.language import t
from anka.workspace import atomic_write, config_root

FILE = "desktop-key.json"
MODIFIERS = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "option": "alt",
    "shift": "shift",
    "cmd": "cmd",
    "command": "cmd",
    "win": "cmd",
}
# Virtual key codes: macOS (Carbon kVK_*) and Windows (VK_*).
MAC_LETTERS = {
    "a": 0x00,
    "s": 0x01,
    "d": 0x02,
    "f": 0x03,
    "h": 0x04,
    "g": 0x05,
    "z": 0x06,
    "x": 0x07,
    "c": 0x08,
    "v": 0x09,
    "b": 0x0B,
    "q": 0x0C,
    "w": 0x0D,
    "e": 0x0E,
    "r": 0x0F,
    "y": 0x10,
    "t": 0x11,
    "o": 0x1F,
    "u": 0x20,
    "i": 0x22,
    "p": 0x23,
    "l": 0x25,
    "j": 0x26,
    "k": 0x28,
    "n": 0x2D,
    "m": 0x2E,
}
MAC_DIGITS = {
    "1": 0x12,
    "2": 0x13,
    "3": 0x14,
    "4": 0x15,
    "6": 0x16,
    "5": 0x17,
    "9": 0x19,
    "7": 0x1A,
    "8": 0x1C,
    "0": 0x1D,
}
MAC_KEYS = {"space": 0x31, "tab": 0x30, "return": 0x24}
MAC_MODIFIER_BITS = {"cmd": 0x100, "shift": 0x200, "alt": 0x800, "ctrl": 0x1000}
WIN_MODIFIER_BITS = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "cmd": 0x8}


class HotkeyError(ValueError):
    pass


@dataclass(frozen=True)
class Combo:
    mods: Tuple[str, ...]
    key: str


def parse(text: str) -> Combo:
    """`ctrl+alt+a` or `cmd+shift+space`: at least one modifier and exactly one key."""
    parts = [part.strip().lower() for part in text.split("+") if part.strip()]
    if not parts:
        raise HotkeyError(t("Name the key with a modifier, such as ctrl+alt+a"))
    mods: list = []
    keys: list = []
    for part in parts:
        if part in MODIFIERS:
            name = MODIFIERS[part]
            if name not in mods:
                mods.append(name)
        else:
            keys.append(part)
    if len(keys) != 1:
        raise HotkeyError(t("Name exactly one key after the modifiers, such as ctrl+alt+a"))
    if not mods:
        raise HotkeyError(t("Use at least one modifier: ctrl, alt, shift or cmd"))
    key = keys[0]
    if not (len(key) == 1 and key.isalnum()) and key not in MAC_KEYS:
        raise HotkeyError(t("This key is not one a shortcut can use: {key}", key=key))
    return Combo(tuple(sorted(mods)), key)


def mac_codes(combo: Combo) -> Tuple[int, int]:
    bits = sum(MAC_MODIFIER_BITS[mod] for mod in combo.mods)
    key = MAC_KEYS.get(combo.key, MAC_LETTERS.get(combo.key, MAC_DIGITS.get(combo.key)))
    return key, bits


def win_codes(combo: Combo) -> Tuple[int, int]:
    bits = sum(WIN_MODIFIER_BITS[mod] for mod in combo.mods)
    key = {"space": 0x20, "tab": 0x09, "return": 0x0D}.get(combo.key)
    return (key if key is not None else ord(combo.key.upper())), bits


class Registrar(Protocol):
    def register(self, combo: Combo) -> bool: ...
    def release(self) -> None: ...


def _system_registrar() -> Optional[Registrar]:
    if sys.platform == "darwin":
        return _CarbonRegistrar()
    if sys.platform == "win32":
        return _WindowsRegistrar()
    return None  # Linux: no such call here; see the desktop settings.


class _HotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _CarbonRegistrar:
    """RegisterEventHotKey from Carbon, which macOS still offers to apps and needs no right for."""

    def __init__(self) -> None:
        import ctypes.util

        self._carbon = ctypes.CDLL(ctypes.util.find_library("Carbon"))
        self._carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        self._carbon.RegisterEventHotKey.restype = ctypes.c_int32
        self._carbon.RegisterEventHotKey.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            _HotKeyID,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self._ref = ctypes.c_void_p()
        self._held = False

    def register(self, combo: Combo) -> bool:
        key, bits = mac_codes(combo)
        if key is None:
            return False
        target = self._carbon.GetApplicationEventTarget()
        status = self._carbon.RegisterEventHotKey(
            key, bits, _HotKeyID(0x414E4B41, 1), target, 0, ctypes.byref(self._ref)
        )
        self._held = status == 0
        return self._held  # Any other status: the key is taken or refused by the system.

    def release(self) -> None:
        if self._held:
            self._carbon.UnregisterEventHotKey(self._ref)
            self._held = False


class _WindowsRegistrar:
    ID = 0x414E4B41 & 0xFFFF

    def __init__(self) -> None:
        self._user = ctypes.windll.user32  # type: ignore[attr-defined]
        self._held = False

    def register(self, combo: Combo) -> bool:
        key, bits = win_codes(combo)
        self._held = bool(self._user.RegisterHotKey(None, self.ID, bits, key))
        return self._held

    def release(self) -> None:
        if self._held:
            self._user.UnregisterHotKey(None, self.ID)
            self._held = False


def check(combo_text: str, registrar: Optional[Registrar] = None) -> str:
    """'free', 'taken', or 'unsupported' here. A key that is free is taken back at once."""
    combo = parse(combo_text)
    tool = registrar if registrar is not None else _system_registrar()
    if tool is None:
        return "unsupported"
    try:
        return "free" if tool.register(combo) else "taken"
    finally:
        tool.release()


def _path(folder: Optional[Path] = None) -> Path:
    return (folder or config_root()) / FILE


def saved(folder: Optional[Path] = None) -> str:
    """The key the user chose, or '' for off (the default: nothing is registered)."""
    try:
        value = json.loads(_path(folder).read_text(encoding="utf-8")).get("key", "")
    except (OSError, ValueError, AttributeError):
        return ""
    return value if isinstance(value, str) else ""


def save(text: str, folder: Optional[Path] = None) -> None:
    """Store the key, or turn it off with 'off'. The combination is checked before it is kept."""
    if text.strip().lower() in {"", "off"}:
        value = ""
    else:
        combo = parse(text)
        value = "+".join([*combo.mods, combo.key])
    _path(folder).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    atomic_write(_path(folder), json.dumps({"key": value}).encode("utf-8"))


WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WINDOWS_HOTKEY_ID = 0x414E  # Below 0xC000: the range an application may use.


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_ulong),
        ("pt", _POINT),
    ]


class HotkeyListener:
    """Calls ``on_press`` when the key is pressed anywhere, while the listener runs (Windows).

    RegisterHotKey ties the key to the thread that registers it, so that thread also reads the
    messages. ``user32`` and ``kernel32`` default to the Windows libraries; tests pass stand-ins.
    """

    def __init__(
        self,
        combo: Combo,
        on_press: Callable[[], None],
        user32: Any = None,
        kernel32: Any = None,
    ) -> None:
        self._combo = combo
        self._on_press = on_press
        self._user32 = user32
        self._kernel32 = kernel32
        self._thread: Optional[threading.Thread] = None
        self._thread_id = 0
        self._ready = threading.Event()
        self.result = ""  # "" when registered, "taken" when another program holds the key.

    def start(self) -> str:
        """Register the key and start listening; returns '' or 'taken'."""
        self._user32 = self._user32 or ctypes.windll.user32  # type: ignore[attr-defined]
        self._kernel32 = self._kernel32 or ctypes.windll.kernel32  # type: ignore[attr-defined]
        self._thread = threading.Thread(target=self._run, name="anka-hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(5)
        return self.result

    def stop(self) -> None:
        """Stop the loop; the key is taken back by the thread that registered it."""
        if self._thread is not None and self._thread_id:
            self._user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread.join(2)
            self._thread = None

    def _run(self) -> None:
        user = self._user32
        self._thread_id = int(self._kernel32.GetCurrentThreadId())
        key, bits = win_codes(self._combo)
        if not user.RegisterHotKey(None, WINDOWS_HOTKEY_ID, bits, key):
            self.result = "taken"
            self._ready.set()
            return
        self._ready.set()
        message = _MSG()
        try:
            while user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message == WM_HOTKEY and message.wParam == WINDOWS_HOTKEY_ID:
                    self._on_press()
        finally:
            user.UnregisterHotKey(None, WINDOWS_HOTKEY_ID)


# macOS: Carbon's hot key calls, from HIToolbox/CarbonEvents.h and CarbonEventsCore.h of the SDK.
# The events arrive on the main loop of the application, which the window's Cocoa loop runs.
K_EVENT_CLASS_KEYBOARD = 0x6B657962  # 'keyb'
K_EVENT_HOTKEY_PRESSED = 5
K_EVENT_HOTKEY_EXCLUSIVE = (
    1  # kEventHotKeyExclusive: refused when another process holds it exclusively.
)
ANKA_SIGNATURE = 0x414E4B41  # 'ANKA'


class CarbonEventTypeSpec(ctypes.Structure):  # struct EventTypeSpec
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


class CarbonEventHotKeyID(ctypes.Structure):  # struct EventHotKeyID
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


# EventHandlerProcPtr: OSStatus (*)(EventHandlerCallRef, EventRef, void *).
CARBON_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


def carbon_prototypes(carbon: Any) -> None:
    """Set the argument and result types of each call, as the SDK declares them."""
    carbon.GetApplicationEventTarget.argtypes = []
    carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
    carbon.InstallEventHandler.argtypes = [
        ctypes.c_void_p,  # EventTargetRef inTarget
        CARBON_HANDLER,  # EventHandlerUPP inHandler
        ctypes.c_ulong,  # ItemCount inNumTypes
        ctypes.POINTER(CarbonEventTypeSpec),  # const EventTypeSpec *inList
        ctypes.c_void_p,  # void *inUserData
        ctypes.POINTER(ctypes.c_void_p),  # EventHandlerRef *outRef
    ]
    carbon.InstallEventHandler.restype = ctypes.c_int32
    carbon.RegisterEventHotKey.argtypes = [
        ctypes.c_uint32,  # UInt32 inHotKeyCode
        ctypes.c_uint32,  # UInt32 inHotKeyModifiers
        CarbonEventHotKeyID,  # EventHotKeyID inHotKeyID, by value
        ctypes.c_void_p,  # EventTargetRef inTarget
        ctypes.c_uint32,  # OptionBits inOptions
        ctypes.POINTER(ctypes.c_void_p),  # EventHotKeyRef *outRef
    ]
    carbon.RegisterEventHotKey.restype = ctypes.c_int32
    carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
    carbon.UnregisterEventHotKey.restype = ctypes.c_int32
    carbon.RemoveEventHandler.argtypes = [ctypes.c_void_p]
    carbon.RemoveEventHandler.restype = ctypes.c_int32


class CarbonHotkey:
    """Calls ``on_press`` on the main loop when the key is pressed (macOS, no accessibility right).

    Registered as exclusive: a second program that asks for the same key exclusively is refused.
    A key another program registered without the exclusive option is not detected here.
    """

    def __init__(self, combo: Combo, on_press: Callable[[], None], carbon: Any = None) -> None:
        self._combo = combo
        self._on_press = on_press
        self._carbon = carbon
        self._hotkey = ctypes.c_void_p()
        self._handler = ctypes.c_void_p()
        self._callback: Optional[object] = None
        self.result = ""

    def start(self) -> str:
        """Register the key on the main loop; returns '' or 'taken'. Never called by the tests."""
        if self._carbon is None:
            self._carbon = ctypes.CDLL(ctypes.util.find_library("Carbon"))
        carbon_prototypes(self._carbon)
        self._callback = CARBON_HANDLER(self._pressed)
        spec = CarbonEventTypeSpec(K_EVENT_CLASS_KEYBOARD, K_EVENT_HOTKEY_PRESSED)
        target = self._carbon.GetApplicationEventTarget()
        status = self._carbon.InstallEventHandler(
            target, self._callback, 1, ctypes.byref(spec), None, ctypes.byref(self._handler)
        )
        if status != 0:
            self.result = "taken"
            return self.result
        key, bits = mac_codes(self._combo)
        status = self._carbon.RegisterEventHotKey(
            key,
            bits,
            CarbonEventHotKeyID(ANKA_SIGNATURE, 1),
            target,
            K_EVENT_HOTKEY_EXCLUSIVE,
            ctypes.byref(self._hotkey),
        )
        if status != 0:
            self.stop()
            self.result = "taken"
        return self.result

    def stop(self) -> None:
        if self._hotkey.value:
            self._carbon.UnregisterEventHotKey(self._hotkey)
            self._hotkey = ctypes.c_void_p()
        if self._handler.value:
            self._carbon.RemoveEventHandler(self._handler)
            self._handler = ctypes.c_void_p()

    def _pressed(self, _call: int, _event: int, _data: int) -> int:
        self._on_press()
        return 0  # noErr: the event is handled.


# Linux, X11 only: Xlib's key grab, from X11/Xlib.h and X11/X.h (libX11). On Wayland there is no
# such call for an application, so the desktop's own shortcut settings must start the command.
X_KEY_PRESS = 2
X_GRAB_MODE_ASYNC = 1
X_LOCK_MASK = 1 << 1  # Caps Lock
X_MOD2_MASK = 1 << 4  # Num Lock, on most keyboards
X_MODIFIER_BITS = {"shift": 1 << 0, "ctrl": 1 << 2, "alt": 1 << 3, "cmd": 1 << 6}
X_BAD_ACCESS = 10
X_EVENT_SIZE = 192  # sizeof(XEvent) on 64-bit systems: the union holds at most 24 longs.
X_ERROR_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


def x11_prototypes(xlib: Any) -> None:
    """Set the argument and result types of each call, as X11/Xlib.h declares them."""
    xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]  # const char *display_name
    xlib.XOpenDisplay.restype = ctypes.c_void_p  # Display *
    xlib.XCloseDisplay.argtypes = [ctypes.c_void_p]
    xlib.XCloseDisplay.restype = ctypes.c_int
    xlib.XStringToKeysym.argtypes = [ctypes.c_char_p]  # const char *string
    xlib.XStringToKeysym.restype = ctypes.c_ulong  # KeySym (XID, unsigned long)
    xlib.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    xlib.XKeysymToKeycode.restype = ctypes.c_ubyte  # KeyCode (unsigned char)
    xlib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    xlib.XDefaultRootWindow.restype = ctypes.c_ulong  # Window (XID)
    xlib.XSetErrorHandler.argtypes = [X_ERROR_HANDLER]  # XErrorHandler handler
    xlib.XSetErrorHandler.restype = ctypes.c_void_p  # the previous XErrorHandler
    xlib.XGrabKey.argtypes = [
        ctypes.c_void_p,  # Display *
        ctypes.c_int,  # int keycode
        ctypes.c_uint,  # unsigned int modifiers
        ctypes.c_ulong,  # Window grab_window
        ctypes.c_int,  # Bool owner_events
        ctypes.c_int,  # int pointer_mode
        ctypes.c_int,  # int keyboard_mode
    ]
    xlib.XGrabKey.restype = ctypes.c_int
    xlib.XUngrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong]
    xlib.XUngrabKey.restype = ctypes.c_int
    xlib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]  # Bool discard
    xlib.XSync.restype = ctypes.c_int
    xlib.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]  # XEvent *
    xlib.XNextEvent.restype = ctypes.c_int
    xlib.XFlush.argtypes = [ctypes.c_void_p]
    xlib.XFlush.restype = ctypes.c_int


def x11_modifiers(combo: Combo) -> int:
    return sum(X_MODIFIER_BITS[mod] for mod in combo.mods)


class X11Hotkey:
    """Calls ``on_press`` from a thread that reads the display, while the grab holds (Linux, X11).

    The panel is opened from that thread, which the window's toolkit may not allow; this is not
    tried on a real X server. Stopping ungrabs the key; the reading thread ends with the process.
    """

    def __init__(self, combo: Combo, on_press: Callable[[], None], xlib: Any = None) -> None:
        self._combo = combo
        self._on_press = on_press
        self._xlib = xlib
        self._display: Optional[int] = None
        self._grabs: list = []
        self._errors: list = []
        self._handler = X_ERROR_HANDLER(self._on_error)
        self.result = ""  # '', 'taken', or 'unsupported' (no X display here).

    def _on_error(self, _display: int, _event: int) -> int:
        self._errors.append(_event)
        return 0

    def start(self) -> str:
        if self._xlib is None:
            if not os.environ.get("DISPLAY"):
                self.result = "unsupported"
                return self.result
            self._xlib = ctypes.CDLL(ctypes.util.find_library("X11"))
        x11_prototypes(self._xlib)
        self._xlib.XSetErrorHandler(self._handler)
        display = self._xlib.XOpenDisplay(None)
        if not display:
            self.result = "unsupported"
            return self.result
        keysym = self._xlib.XStringToKeysym(self._combo.key.encode("ascii"))
        keycode = self._xlib.XKeysymToKeycode(display, keysym)
        if not keycode:
            self._xlib.XCloseDisplay(display)
            self.result = "unsupported"
            return self.result
        self._display = display
        root = self._xlib.XDefaultRootWindow(display)
        base = x11_modifiers(self._combo)
        # Caps Lock and Num Lock must not stop the key: each combination is grabbed too.
        for extra in (0, X_LOCK_MASK, X_MOD2_MASK, X_LOCK_MASK | X_MOD2_MASK):
            self._xlib.XGrabKey(
                display, keycode, base | extra, root, 1, X_GRAB_MODE_ASYNC, X_GRAB_MODE_ASYNC
            )
            self._grabs.append((keycode, base | extra, root))
        self._xlib.XSync(display, 0)  # A refused grab reports BadAccess now, to the handler.
        if self._errors:
            self.stop()
            self.result = "taken"
            return self.result
        threading.Thread(target=self._read, name="anka-x11-hotkey", daemon=True).start()
        return self.result

    def _read(self) -> None:
        buffer = ctypes.create_string_buffer(X_EVENT_SIZE)
        while self._display:
            if self._xlib.XNextEvent(self._display, buffer) != 0:
                continue
            if ctypes.c_int.from_buffer(buffer).value == X_KEY_PRESS:
                self._on_press()

    def stop(self) -> None:
        if self._display:
            for keycode, modifiers, root in self._grabs:
                self._xlib.XUngrabKey(self._display, keycode, modifiers, root)
            self._grabs = []
            self._xlib.XFlush(self._display)
            self._display = None
