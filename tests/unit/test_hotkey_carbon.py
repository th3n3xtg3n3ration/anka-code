# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The macOS key listener: checked against the SDK headers, run with fakes (no key is registered)."""

import ctypes
import re
import subprocess
from pathlib import Path

import pytest

from anka.desktop import hotkey


def _sdk_headers():
    try:
        sdk = subprocess.run(
            ["xcrun", "--show-sdk-path"], capture_output=True, text=True, timeout=20
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    base = (
        Path(sdk)
        / "System/Library/Frameworks/Carbon.framework/Versions/A/Frameworks/HIToolbox.framework/Versions/A/Headers"
    )
    if not (base / "CarbonEvents.h").exists():
        return None
    return base


HEADERS = _sdk_headers()
needs_sdk = pytest.mark.skipif(HEADERS is None, reason="the macOS SDK headers are not here")


def _text(name):
    return (HEADERS / name).read_text(encoding="latin-1")


def _params(function, text):
    """The parameter count of the declaration: a line that starts with the name, not a comment."""
    match = re.search(rf"^{function}\(([^)]*)\)", text, re.M)
    assert match, function
    inner = " ".join(match.group(1).split())
    return 0 if inner in ("", "void") else inner.count(",") + 1


@needs_sdk
def test_each_call_has_the_parameters_the_header_declares():
    events = _text("CarbonEvents.h") + _text("CarbonEventsCore.h")
    wanted = {
        "GetApplicationEventTarget": 0,
        "RegisterEventHotKey": 6,
        "UnregisterEventHotKey": 1,
        "RemoveEventHandler": 1,
    }
    for name, count in wanted.items():
        assert _params(name, events) == count, name
    handler = _text("CarbonEventsCore.h")
    assert _params("InstallEventHandler", handler) == 6


@needs_sdk
def test_the_constants_are_the_headers_values():
    events = _text("CarbonEvents.h")
    assert re.search(r"kEventHotKeyPressed\s*=\s*5\b", events)
    assert re.search(r"kEventClassKeyboard\s*=\s*'keyb'", events)
    assert re.search(r"kEventHotKeyExclusive\s*=\s*\(1 << 0\)", events)
    keys = _text("Events.h")
    for letter, code in hotkey.MAC_LETTERS.items():
        match = re.search(rf"kVK_ANSI_{letter.upper()}\s*=\s*0x([0-9A-Fa-f]+)", keys)
        assert match and int(match.group(1), 16) == code, letter
    for digit, code in hotkey.MAC_DIGITS.items():
        match = re.search(rf"kVK_ANSI_{digit}\s*=\s*0x([0-9A-Fa-f]+)", keys)
        assert match and int(match.group(1), 16) == code, digit
    assert re.search(r"kVK_Space\s*=\s*0x31", keys) and hotkey.MAC_KEYS["space"] == 0x31
    assert re.search(r"kVK_Tab\s*=\s*0x30", keys) and hotkey.MAC_KEYS["tab"] == 0x30
    assert re.search(r"kVK_Return\s*=\s*0x24", keys) and hotkey.MAC_KEYS["return"] == 0x24
    assert hotkey.MAC_MODIFIER_BITS == {
        "cmd": 1 << 8,
        "shift": 1 << 9,
        "alt": 1 << 11,
        "ctrl": 1 << 12,
    }


class FakeCarbon:
    """Records the calls; the handler and the hot key are plain Python values."""

    def __init__(self, install_status=0, register_status=0):
        self.install_status = install_status
        self.register_status = register_status
        self.calls = []
        self.handler = None

        def GetApplicationEventTarget():
            return 0x7A

        def InstallEventHandler(target, proc, count, spec, data, out):
            self.calls.append(("install", count))
            self.handler = proc
            out._obj.value = 0x11
            return self.install_status

        def RegisterEventHotKey(code, bits, hot_id, target, options, out):
            self.calls.append(("register", code, bits, hot_id.signature, hot_id.id, options))
            out._obj.value = 0x22
            return self.register_status

        def UnregisterEventHotKey(ref):
            self.calls.append(("unregister", ref.value))
            return 0

        def RemoveEventHandler(ref):
            self.calls.append(("remove", ref.value))
            return 0

        self.GetApplicationEventTarget = GetApplicationEventTarget
        self.InstallEventHandler = InstallEventHandler
        self.RegisterEventHotKey = RegisterEventHotKey
        self.UnregisterEventHotKey = UnregisterEventHotKey
        self.RemoveEventHandler = RemoveEventHandler


def test_a_press_runs_the_panel_and_stop_takes_the_key_back():
    seen = []
    fake = FakeCarbon()
    listener = hotkey.CarbonHotkey(
        hotkey.parse("cmd+shift+space"), lambda: seen.append(1), carbon=fake
    )
    assert listener.start() == ""
    fake.handler(0, 0, 0)  # The event loop calls the handler on the main thread.
    assert seen == [1]
    listener.stop()
    assert ("register", 0x31, (1 << 8) | (1 << 9), 0x414E4B41, 1, 1) in fake.calls
    assert ("unregister", 0x22) in fake.calls and ("remove", 0x11) in fake.calls


def test_a_key_already_held_exclusively_is_taken():
    fake = FakeCarbon(register_status=-9878)
    listener = hotkey.CarbonHotkey(hotkey.parse("cmd+a"), lambda: None, carbon=fake)
    assert listener.start() == "taken"
    assert ("remove", 0x11) in fake.calls


def test_a_failed_handler_install_is_taken_and_nothing_is_registered():
    fake = FakeCarbon(install_status=-9866)
    listener = hotkey.CarbonHotkey(hotkey.parse("cmd+a"), lambda: None, carbon=fake)
    assert listener.start() == "taken"
    assert not any(call[0] == "register" for call in fake.calls)


def test_prototypes_are_set_on_the_library():
    fake = FakeCarbon()
    hotkey.carbon_prototypes(fake)
    assert fake.RegisterEventHotKey.argtypes[2] is hotkey.CarbonEventHotKeyID
    assert fake.RegisterEventHotKey.argtypes[4] is ctypes.c_uint32
    assert fake.InstallEventHandler.argtypes[2] is ctypes.c_ulong
