# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The macOS side of desk.py: a picture by screencapture, the mouse and keys by Quartz, presses by
accessibility (osascript with fixed scripts; names come in as arguments, never inside a script).

Nothing here runs on import. Other systems get no backend: ``available()`` says why.
"""

from __future__ import annotations

import atexit
import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from ctypes import c_bool, c_double, c_uint16, c_uint32, c_void_p
from typing import Any, Dict, List, Optional, Tuple

from anka.cli.language import t

SCREENCAPTURE = "/usr/sbin/screencapture"
OSASCRIPT = "/usr/bin/osascript"
OPEN = "/usr/bin/open"
LSAPPINFO = "/usr/bin/lsappinfo"
CORE_GRAPHICS = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
CORE_FOUNDATION = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
TIME_LIMIT = 10
# Virtual key codes of the keys Anka presses by name (macOS keyboard layout, US).
KEYS = {
    "Enter": 36,
    "Tab": 48,
    "Escape": 53,
    "Space": 49,
    "Backspace": 51,
    "ArrowUp": 126,
    "ArrowDown": 125,
    "PageUp": 116,
    "PageDown": 121,
}
HID_STATE = 1
ANY_INPUT = 0xFFFFFFFF
HID_TAP = 0
MOUSE_MOVED, LEFT_DOWN, LEFT_UP = 5, 1, 2
RIGHT_DOWN, RIGHT_UP = 3, 4

FRONT = (
    'tell application "System Events" to get name of first application process '
    "whose frontmost is true"
)
# Presses the first button of the front window whose name is the one given (argv 2); "no" if none.
PRESS = """on run argv
tell application "System Events"
  set proc to first application process whose name is (item 1 of argv)
  if (count of windows of proc) is 0 then return "no"
  set found to every button of front window of proc whose name is (item 2 of argv)
  if (count of found) is 0 then return "no"
  perform action "AXPress" of item 1 of found
  return "yes"
end tell
end run"""
# Whether the field with the keyboard focus is a password field (argv 1 is the program's name).
SECURE = """on run argv
tell application "System Events"
  set proc to first application process whose name is (item 1 of argv)
  try
    set focused to value of attribute "AXFocusedUIElement" of proc
    set role to value of attribute "AXSubrole" of focused
    if role is "AXSecureTextField" then return "yes"
  end try
  return "no"
end tell
end run"""


# The things of the front window, one line each: role, name, value, secure flag, place and size.
# Fields are tab-separated; a tab or line break inside a name is turned into a space. No argument
# is put into the script except the program's name.
ELEMENTS = """on run argv
tell application "System Events"
  set proc to first application process whose name is (item 1 of argv)
  if (count of windows of proc) is 0 then return ""
  set out to ""
  repeat with el in (entire contents of front window of proc)
    try
      set r to role of el as text
      set n to ""
      set v to ""
      set secure to "no"
      try
        set n to name of el as text
      end try
      try
        set v to value of el as text
      end try
      try
        if (value of attribute "AXSubrole" of el as text) is "AXSecureTextField" then
          set secure to "yes"
          set v to ""
        end if
      end try
      set p to position of el
      set sz to size of el
      set line to r & tab & n & tab & v & tab & secure & tab & (item 1 of p) & tab & (item 2 of p) & tab & (item 1 of sz) & tab & (item 2 of sz)
      set out to out & line & linefeed
    end try
  end repeat
  return out
end tell
end run"""
# Gives the keyboard focus to the first thing of the front window with the name given (argv 2).
FOCUS = """on run argv
tell application "System Events"
  set proc to first application process whose name is (item 1 of argv)
  if (count of windows of proc) is 0 then return "no"
  repeat with el in (entire contents of front window of proc)
    try
      if (name of el as text) is (item 2 of argv) then
        set value of attribute "AXFocused" of el to true
        return "yes"
      end if
    end try
  end repeat
  return "no"
end tell
end run"""
# The first window of the program that is on the screen and in the normal layer, by its owner name.
WINDOW_KEYS = ("kCGWindowOwnerName", "kCGWindowNumber", "kCGWindowLayer")
ON_SCREEN_NO_DESKTOP = 1 | 16
UTF8 = 0x08000100
CF_SINT32 = 3
ROLE_AX = re.compile(r"^AX")
BUNDLE = re.compile(r'"CFBundleIdentifier"\s*=\s*"([^"]+)"')


def _role(raw: str, subrole: str = "") -> str:
    """A system role as the model reads it: AXTextField is "text field"."""
    if subrole == "AXSecureTextField" or raw == "AXSecureTextField":
        return "password field"
    name = ROLE_AX.sub("", raw)
    return re.sub(r"(?<!^)([A-Z])", r" \1", name).lower() or "thing"


def available() -> str:
    """Empty when the desktop can be used here; otherwise one plain sentence why not."""
    if sys.platform != "darwin":
        return t("Anka can use the desktop with the mouse and keys on macOS only, for now.")
    if not os.path.exists(SCREENCAPTURE) or not os.path.exists(OSASCRIPT):
        return t("This Mac has no screen capture or script tool that Anka can use.")
    return ""


APP_FOLDERS = ("/Applications", "/Applications/Utilities", "/System/Applications", "~/Applications")


def installed(program: str) -> bool:
    """Whether this Mac has a program of this name, so that "open Header and ..." stays a request.

    The names of the usual folders come first; the search of the system knows the names in the
    user's language too ("Notlar" for Notes). Nothing is started.
    """
    name = " ".join(program.split())
    if sys.platform != "darwin" or not name:
        return False
    for folder in APP_FOLDERS:
        try:
            apps = os.listdir(os.path.expanduser(folder))
        except OSError:
            continue
        if any(app.lower() == f"{name.lower()}.app" for app in apps):
            return True
    if any(mark in name for mark in "\"'\\*"):
        return False
    wanted = (
        "kMDItemContentType == 'com.apple.application-bundle' && "
        f'(kMDItemDisplayName == "{name}"cd || kMDItemDisplayName == "{name}.app"cd)'
    )
    try:
        found = subprocess.run(
            ["/usr/bin/mdfind", wanted], capture_output=True, text=True, timeout=3, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return bool(found.stdout.strip())


class MacDesk:
    """The desktop of this Mac; every call here touches the user's real screen."""

    def __init__(self) -> None:
        why = available()
        if why:
            raise RuntimeError(why)
        self.folder = tempfile.mkdtemp(prefix="anka-desk-")
        self.count = 0
        self._cg = ctypes.CDLL(CORE_GRAPHICS)
        self._cf = ctypes.CDLL(CORE_FOUNDATION)
        self._prepare()
        atexit.register(self.close)

    def _prepare(self) -> None:
        class Point(ctypes.Structure):
            _fields_ = [("x", c_double), ("y", c_double)]

        self.Point = Point
        cg = self._cg
        cg.CGEventCreate.restype = c_void_p
        cg.CGEventCreate.argtypes = [c_void_p]
        cg.CGEventGetLocation.restype = Point
        cg.CGEventGetLocation.argtypes = [c_void_p]
        cg.CGEventCreateMouseEvent.restype = c_void_p
        cg.CGEventCreateMouseEvent.argtypes = [c_void_p, c_uint32, Point, c_uint32]
        cg.CGEventSetIntegerValueField.argtypes = [c_void_p, c_uint32, ctypes.c_int64]
        cg.CGEventPost.argtypes = [c_uint32, c_void_p]
        cg.CGEventCreateKeyboardEvent.restype = c_void_p
        cg.CGEventCreateKeyboardEvent.argtypes = [c_void_p, c_uint16, c_bool]
        cg.CGEventKeyboardSetUnicodeString.argtypes = [c_void_p, ctypes.c_ulong, ctypes.c_void_p]
        cg.CGEventSourceSecondsSinceLastEventType.restype = c_double
        cg.CGEventSourceSecondsSinceLastEventType.argtypes = [c_uint32, c_uint32]
        self._cf.CFRelease.argtypes = [c_void_p]

    def _release(self, event: Optional[int]) -> None:
        if event:
            self._cf.CFRelease(c_void_p(event))

    def frontmost(self) -> str:
        return _osa(FRONT, [])

    def picture(self, program: str) -> str:
        """A picture of the program's own front window, kept in a folder of Anka's until the run ends.

        The whole screen is never taken: when the window cannot be found, there is no picture.
        """
        window = self._window_id(program)
        if not window:
            return ""
        self.count += 1
        path = os.path.join(self.folder, f"look-{self.count}.png")
        subprocess.run(
            [SCREENCAPTURE, "-x", "-o", "-l", str(window), "-t", "png", path],
            timeout=TIME_LIMIT,
            check=True,
        )
        return path

    def _window_id(self, program: str) -> int:
        """The window number of the program's first normal window on the screen; 0 when none."""
        cg, cf = self._cg, self._cf
        cg.CGWindowListCopyWindowInfo.restype = c_void_p
        cg.CGWindowListCopyWindowInfo.argtypes = [c_uint32, c_uint32]
        cf.CFArrayGetCount.restype = ctypes.c_long
        cf.CFArrayGetCount.argtypes = [c_void_p]
        cf.CFArrayGetValueAtIndex.restype = c_void_p
        cf.CFArrayGetValueAtIndex.argtypes = [c_void_p, ctypes.c_long]
        cf.CFDictionaryGetValue.restype = c_void_p
        cf.CFDictionaryGetValue.argtypes = [c_void_p, c_void_p]
        cf.CFStringCreateWithCString.restype = c_void_p
        cf.CFStringCreateWithCString.argtypes = [c_void_p, ctypes.c_char_p, c_uint32]
        cf.CFStringGetCString.restype = c_bool
        cf.CFStringGetCString.argtypes = [c_void_p, ctypes.c_char_p, ctypes.c_long, c_uint32]
        cf.CFNumberGetValue.restype = c_bool
        cf.CFNumberGetValue.argtypes = [c_void_p, ctypes.c_int, c_void_p]
        windows = cg.CGWindowListCopyWindowInfo(ON_SCREEN_NO_DESKTOP, 0)
        if not windows:
            return 0
        keys = {
            name: cf.CFStringCreateWithCString(None, name.encode(), UTF8) for name in WINDOW_KEYS
        }
        try:
            for index in range(cf.CFArrayGetCount(windows)):
                info = cf.CFArrayGetValueAtIndex(windows, index)
                owner = _cf_text(cf, cf.CFDictionaryGetValue(info, keys["kCGWindowOwnerName"]))
                layer = _cf_int(cf, cf.CFDictionaryGetValue(info, keys["kCGWindowLayer"]))
                if owner == program and layer == 0:
                    return _cf_int(cf, cf.CFDictionaryGetValue(info, keys["kCGWindowNumber"]))
            return 0
        finally:
            for key in keys.values():
                cf.CFRelease(c_void_p(key))
            cf.CFRelease(c_void_p(windows))

    def pointer(self) -> Tuple[float, float]:
        event = self._cg.CGEventCreate(None)
        try:
            point = self._cg.CGEventGetLocation(c_void_p(event))
            return point.x, point.y
        finally:
            self._release(event)

    def _mouse(self, kind: int, x: float, y: float, count: int = 1, button_down: int = 0) -> None:
        event = self._cg.CGEventCreateMouseEvent(None, kind, self.Point(x, y), button_down)
        try:
            self._cg.CGEventSetIntegerValueField(c_void_p(event), 1, count)  # click state
            self._cg.CGEventPost(HID_TAP, c_void_p(event))
        finally:
            self._release(event)

    def move(self, x: float, y: float) -> None:
        self._mouse(MOUSE_MOVED, x, y)
        time.sleep(0.02)  # Lets the hover and the menu of the page come up.

    def click(self, x: float, y: float, count: int = 1) -> None:
        self.move(x, y)
        for step in range(count):
            self._mouse(LEFT_DOWN, x, y, step + 1, 0)
            self._mouse(LEFT_UP, x, y, step + 1, 0)

    def key(self, name: str) -> None:
        code = KEYS.get(name)
        if code is None:
            raise ValueError(name)
        for down in (True, False):
            event = self._cg.CGEventCreateKeyboardEvent(None, code, down)
            try:
                self._cg.CGEventPost(HID_TAP, c_void_p(event))
            finally:
                self._release(event)

    def type_text(self, text: str) -> None:
        for char in text:
            # One character at a time, as UTF-16 units: the keyboard layout is not needed.
            units = char.encode("utf-16-le")
            buffer = (c_uint16 * (len(units) // 2))(
                *[int.from_bytes(units[i : i + 2], "little") for i in range(0, len(units), 2)]
            )
            for down in (True, False):
                event = self._cg.CGEventCreateKeyboardEvent(None, 0, down)
                try:
                    self._cg.CGEventKeyboardSetUnicodeString(c_void_p(event), len(buffer), buffer)
                    self._cg.CGEventPost(HID_TAP, c_void_p(event))
                finally:
                    self._release(event)

    def ax_press(self, program: str, name: str) -> bool:
        return _osa(PRESS, [program, name]) == "yes"

    def elements(self, program: str) -> List[Dict[str, Any]]:
        """The things of the front window, read from the accessibility tree; none if it cannot be read."""
        text = _osa(ELEMENTS, [program], timeout=TIME_LIMIT * 3)
        items: List[Dict[str, Any]] = []
        for line in text.splitlines():
            parts = line.split("\t")
            if len(parts) != 8:
                continue
            raw, name, value, secure, x, y, width, height = parts
            numbers = [_number(v) for v in (x, y, width, height)]
            items.append(
                {
                    "role": _role(raw),
                    "name": name,
                    "value": value,
                    "secure": secure == "yes" or raw == "AXSecureTextField",
                    "x": numbers[0],
                    "y": numbers[1],
                    "width": numbers[2],
                    "height": numbers[3],
                }
            )
        return items

    def ax_focus(self, program: str, name: str) -> bool:
        return _osa(FOCUS, [program, name]) == "yes"

    def bundle_id(self, program: str) -> str:
        """The bundle id the system gives the program; "" when it cannot be read."""
        result = subprocess.run(
            [LSAPPINFO, "info", "-only", "bundleid", program],
            capture_output=True,
            text=True,
            timeout=TIME_LIMIT,
        )
        found = BUNDLE.search(result.stdout or "") if result.returncode == 0 else None
        return found.group(1) if found else ""

    def focused_secure(self) -> bool:
        # Only a clear "no" lets typing go on; a script that fails says nothing, so it is refused.
        return _osa(SECURE, [self.frontmost()]) != "no"

    def activate(self, program: str) -> None:
        """Bring the program to the front, by its name, with a fixed command."""
        subprocess.run([OPEN, "-a", program], timeout=TIME_LIMIT, check=True)

    def close(self) -> None:
        """Delete the pictures of this run; also when the console exits without an end."""
        shutil.rmtree(self.folder, ignore_errors=True)

    def idle_seconds(self) -> float:
        return float(self._cg.CGEventSourceSecondsSinceLastEventType(HID_STATE, ANY_INPUT))


def _osa(script: str, args: list, timeout: float = TIME_LIMIT) -> str:
    """Run a fixed script with its arguments; no shell, and no text of the program goes into the script."""
    result = subprocess.run(
        [OSASCRIPT, "-e", script, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        encoding="utf-8",
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def _number(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return 0.0


def _cf_text(cf: Any, value: Optional[int]) -> str:
    """The text of a Core Foundation string, or "" when there is none."""
    if not value:
        return ""
    buffer = ctypes.create_string_buffer(512)
    return (
        buffer.value.decode("utf-8")
        if cf.CFStringGetCString(c_void_p(value), buffer, 512, UTF8)
        else ""
    )


def _cf_int(cf: Any, value: Optional[int]) -> int:
    """The whole number of a Core Foundation number, or 0 when there is none."""
    if not value:
        return 0
    number = ctypes.c_int32(0)
    return (
        number.value if cf.CFNumberGetValue(c_void_p(value), CF_SINT32, ctypes.byref(number)) else 0
    )
