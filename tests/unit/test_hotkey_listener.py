# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The Windows key listener, with the system calls replaced: no key is registered on this computer."""

import threading

from anka.desktop import hotkey


class FakeUser32:
    def __init__(self, free=True, presses=1):
        self.free = free
        self.presses = presses
        self.registered = []
        self.unregistered = []
        self.quit_posted = []
        self.messages = []
        self.stop = threading.Event()

    def RegisterHotKey(self, hwnd, key_id, bits, key):
        self.registered.append((hwnd, key_id, bits, key))
        return self.free

    def UnregisterHotKey(self, hwnd, key_id):
        self.unregistered.append(key_id)
        return True

    def GetMessageW(self, message, hwnd, low, high):
        target = message._obj
        if self.presses:
            self.presses -= 1
            target.message = hotkey.WM_HOTKEY
            target.wParam = hotkey.WINDOWS_HOTKEY_ID
            return 1
        target.message = hotkey.WM_QUIT
        self.stop.wait(2)
        return 0

    def PostThreadMessageW(self, thread_id, message, wparam, lparam):
        self.quit_posted.append((thread_id, message))
        self.stop.set()
        return True


class FakeKernel32:
    def GetCurrentThreadId(self):
        return 4242


def test_the_codes_for_ctrl_alt_a_are_the_windows_ones():
    combo = hotkey.parse("ctrl+alt+a")
    assert hotkey.win_codes(combo) == (0x41, 0x1 | 0x2)


def test_a_press_calls_the_panel_and_the_key_is_taken_back():
    user = FakeUser32(presses=2)
    seen = []
    listener = hotkey.HotkeyListener(
        hotkey.parse("ctrl+alt+a"), lambda: seen.append(1), user32=user, kernel32=FakeKernel32()
    )
    assert listener.start() == ""
    user.stop.wait(2)
    listener.stop()
    assert len(seen) == 2
    assert user.registered == [(None, hotkey.WINDOWS_HOTKEY_ID, 3, 0x41)]
    assert user.unregistered == [hotkey.WINDOWS_HOTKEY_ID]
    assert user.quit_posted == [(4242, hotkey.WM_QUIT)]


def test_a_key_held_by_another_program_is_told_and_not_listened_to():
    user = FakeUser32(free=False)
    seen = []
    listener = hotkey.HotkeyListener(
        hotkey.parse("ctrl+alt+a"), lambda: seen.append(1), user32=user, kernel32=FakeKernel32()
    )
    assert listener.start() == "taken"
    listener.stop()
    assert seen == [] and user.unregistered == []


def test_other_messages_do_not_call_the_panel():
    user = FakeUser32(presses=0)
    seen = []
    listener = hotkey.HotkeyListener(
        hotkey.parse("ctrl+alt+a"), lambda: seen.append(1), user32=user, kernel32=FakeKernel32()
    )
    listener.start()
    user.stop.wait(2)
    listener.stop()
    assert seen == []
