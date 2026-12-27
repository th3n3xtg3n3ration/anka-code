# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The X11 key grab, checked against the Xlib header and run with a fake libX11: nothing is grabbed."""

import ctypes
import re
import threading
from pathlib import Path

import pytest

from anka.desktop import hotkey

HEADER = Path("/opt/homebrew/include/X11/Xlib.h")
X_HEADER = Path("/opt/homebrew/include/X11/X.h")
needs_header = pytest.mark.skipif(not HEADER.exists(), reason="the X11 headers are not here")


def _params(name, text):
    match = re.search(rf"\b{name}\s*\(([^)]*)\)\s*;", text)
    assert match, name
    inner = re.sub(r"/\*.*?\*/", "", match.group(1), flags=re.S)
    inner = " ".join(inner.split())
    return 0 if inner in ("", "void") else inner.count(",") + 1


@needs_header
def test_each_call_has_the_parameters_the_header_declares():
    text = HEADER.read_text(encoding="latin-1")
    expected = {
        "XOpenDisplay": 1,
        "XCloseDisplay": 1,
        "XStringToKeysym": 1,
        "XKeysymToKeycode": 2,
        "XDefaultRootWindow": 1,
        "XSetErrorHandler": 1,
        "XGrabKey": 7,
        "XUngrabKey": 4,
        "XSync": 2,
        "XNextEvent": 2,
        "XFlush": 1,
    }
    for name, count in expected.items():
        assert _params(name, text) == count, name


@needs_header
def test_the_constants_are_the_headers_values():
    text = X_HEADER.read_text(encoding="latin-1")
    assert re.search(r"#define KeyPress\s+2\b", text)
    assert re.search(r"#define GrabModeAsync\s+1\b", text)
    assert re.search(r"#define LockMask\s+\(1<<1\)", text)
    assert re.search(r"#define Mod2Mask\s+\(1<<4\)", text)
    assert re.search(r"#define Mod4Mask\s+\(1<<6\)", text)
    assert re.search(r"#define ControlMask\s+\(1<<2\)", text)
    assert re.search(r"#define Mod1Mask\s+\(1<<3\)", text)
    assert re.search(r"#define ShiftMask\s+\(1<<0\)", text)
    assert hotkey.X_MODIFIER_BITS == {"shift": 1, "ctrl": 4, "alt": 8, "cmd": 64}


class FakeXlib:
    """Records calls. ``taken`` makes the grab fail the way the server does: BadAccess to the handler."""

    def __init__(self, taken=False, event=True):
        self.taken = taken
        self.event = event
        self.calls = []
        self.handler = None
        self.pressed = threading.Event()
        self.stop = threading.Event()

        def XOpenDisplay(name):
            self.calls.append(("open", name))
            return 0x1000

        def XCloseDisplay(display):
            self.calls.append(("close", display))
            return 0

        def XStringToKeysym(text):
            names = {b"space": 0x20, b"a": 0x61}  # The X keysyms of the names used here.
            return names.get(text, 0)

        def XKeysymToKeycode(display, keysym):
            return 38

        def XDefaultRootWindow(display):
            return 0x2000

        def XSetErrorHandler(handler):
            self.handler = handler
            return None

        def XGrabKey(display, keycode, modifiers, root, owner, pointer, keyboard):
            self.calls.append(("grab", keycode, modifiers, root, owner, pointer, keyboard))
            if self.taken:
                self.handler(display, 0)  # BadAccess goes to the error handler.
            return 0

        def XUngrabKey(display, keycode, modifiers, root):
            self.calls.append(("ungrab", keycode, modifiers, root))
            return 0

        def XSync(display, discard):
            self.calls.append(("sync", discard))
            return 0

        def XFlush(display):
            return 0

        def XNextEvent(display, buffer):
            if self.event and not self.pressed.is_set():
                ctypes.c_int.from_buffer(buffer).value = hotkey.X_KEY_PRESS
                self.pressed.set()
                return 0
            self.stop.wait(5)
            return 0

        for name, function in list(locals().items()):
            if name.startswith("X") and callable(function):
                setattr(self, name, function)


def test_the_key_is_grabbed_with_caps_and_num_lock_too():
    fake = FakeXlib()
    listener = hotkey.X11Hotkey(hotkey.parse("ctrl+alt+a"), lambda: None, xlib=fake)
    assert listener.start() == ""
    grabs = [call for call in fake.calls if call[0] == "grab"]
    assert sorted(call[2] for call in grabs) == sorted([12, 12 | 2, 12 | 16, 12 | 18])
    assert all(call[1] == 38 and call[3] == 0x2000 and call[4] == 1 for call in grabs)
    listener.stop()
    assert len([call for call in fake.calls if call[0] == "ungrab"]) == 4
    fake.stop.set()


def test_a_refused_grab_is_taken_and_nothing_stays_grabbed():
    fake = FakeXlib(taken=True)
    listener = hotkey.X11Hotkey(hotkey.parse("ctrl+alt+a"), lambda: None, xlib=fake)
    assert listener.start() == "taken"
    assert len([call for call in fake.calls if call[0] == "ungrab"]) == 4


def test_a_press_calls_the_panel():
    seen = []
    fake = FakeXlib()
    listener = hotkey.X11Hotkey(hotkey.parse("cmd+shift+space"), lambda: seen.append(1), xlib=fake)
    assert listener.start() == ""
    assert fake.pressed.wait(5)
    for _ in range(100):
        if seen:
            break
        threading.Event().wait(0.05)
    assert seen == [1]
    listener.stop()
    fake.stop.set()


def test_wayland_or_no_display_is_unsupported(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    listener = hotkey.X11Hotkey(hotkey.parse("ctrl+alt+a"), lambda: None)
    assert listener.start() == "unsupported"


def test_the_desktop_names_the_real_command():
    from anka import desktop

    assert "anka desktop --ask" in desktop.HOTKEY_UNSUPPORTED
