# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Using desktop programs with the mouse and keys: each rule, from the console and from the run."""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest

from anka.agent import desk, desk_mac, desk_pointer
from anka.cli import desk_console, plain_words


@pytest.fixture(autouse=True)
def no_real_pointer(monkeypatch):
    """No test starts a pointer window: the helper is refused, whatever this computer has."""

    def refused():
        raise AssertionError("a test must not start the pointer window")

    monkeypatch.setattr(desk_pointer, "available", lambda: "the pointer is not shown in tests")
    monkeypatch.setattr(desk_pointer, "_spawn", refused)


class FakeBackend:
    """The same methods as the Mac backend, with the screen kept in plain fields."""

    def __init__(self, front="Notes", idle=1000.0, pointer=(10.0, 10.0), secure=False, ax=True):
        self.things = []
        self.focus_ok = True
        self.bundle = "com.apple.Notes"
        self.front = front
        self.idle = idle
        self.where = pointer
        self.secure = secure
        self.ax = ax
        self.calls = []
        self.pictures = 0

    def frontmost(self):
        self.calls.append(("frontmost",))
        return self.front

    def picture(self, program=""):
        self.pictures += 1
        self.calls.append(("picture",))
        return f"/tmp/look-{self.pictures}.png"

    def elements(self, program):
        self.calls.append(("elements",))
        return [dict(item) for item in self.things]

    def ax_focus(self, program, name):
        self.calls.append(("ax_focus", name))
        return self.focus_ok

    def bundle_id(self, program):
        return self.bundle

    def pointer(self):
        return self.where

    def move(self, x, y):
        self.calls.append(("move", x, y))
        self.where = (x, y)

    def click(self, x, y, count=1):
        self.calls.append(("click", x, y, count))

    def key(self, name):
        self.calls.append(("key", name))

    def type_text(self, text):
        self.calls.append(("type", text))

    def ax_press(self, program, name):
        self.calls.append(("ax_press", program, name))
        return self.ax

    def focused_secure(self):
        return self.secure

    def idle_seconds(self):
        return self.idle

    def activate(self, program):
        self.calls.append(("activate", program))

    def close(self):
        self.calls.append(("close",))


class Clock:
    """A clock the test moves; the run reads it, so no real time passes."""

    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def make(backend=None, answers=(True,), unattended=False):
    asked = []
    queue = list(answers)

    def ask(question):
        asked.append(question)
        return queue.pop(0) if queue else False

    clock = Clock()
    run = desk.Desk(
        backend or FakeBackend(), ask, unattended=unattended, clock=clock, pictures=True
    )
    run.asked = asked
    run.clock_now = clock
    return run


@pytest.mark.parametrize(
    "program",
    [
        "Terminal",
        "iTerm2",
        "Ghostty",
        "1Password",
        "Bitwarden",
        "Keychain Access",
        "System Settings",
        "Windows Settings",
        "My Bank",
        "Revolut",
        "Wallet",
        "-app",
        "",
        "Safari",
        "Google Chrome",
        "Anka",
        "Claude",
        "Cursor",
        "Visual Studio Code",
        "Script Editor",
        "Activity Monitor",
        "AnyDesk",
        "Parallels Desktop",
    ],
)
def test_some_programs_are_never_used(program):
    assert desk.refusal(program)
    run = make(answers=(True,))
    with pytest.raises(desk.Refused):
        run.allow(program)
    assert run.granted == set() and run.asked == []  # Refused before anyone is asked.


def test_an_ordinary_program_is_asked_about_once():
    run = make(answers=(True,))
    run.allow("Notes")
    run.allow("Notes")
    assert run.granted == {"Notes"}
    assert len(run.asked) == 1 and "Notes" in run.asked[0]


def test_a_no_grants_nothing():
    run = make(answers=(False,))
    with pytest.raises(desk.Refused):
        run.allow("Notes")
    assert run.granted == set()


def test_unattended_work_never_uses_the_desktop():
    run = make(unattended=True, answers=(True,))
    with pytest.raises(desk.Refused):
        run.allow("Notes")
    run.granted.add("Notes")
    with pytest.raises(desk.Refused):
        run.look("Notes")
    assert run.asked == []


def test_an_act_needs_the_program_allowed_and_in_front():
    backend = FakeBackend(front="TextEdit")
    run = make(backend)
    with pytest.raises(desk.Refused):
        run.look("Notes")  # Not allowed yet.
    run.granted.add("Notes")
    with pytest.raises(desk.Refused):
        run.look("Notes")  # Allowed, but not in front: no picture of another program.
    assert ("picture",) not in backend.calls


def test_a_picture_is_taken_before_each_act():
    backend = FakeBackend()
    run = make(backend)
    run.granted.add("Notes")
    assert run.press("Notes", "New") == "/tmp/look-1.png"
    assert backend.calls.index(("picture",)) < backend.calls.index(("ax_press", "Notes", "New"))


def test_the_user_moving_the_mouse_stops_the_run_at_once():
    backend = FakeBackend()
    run = make(backend)
    run.granted.add("Notes")
    run.clock_now.now = 100.0
    run.key("Notes", "Tab")  # Sets when Anka last acted; the pointer is noted then.
    run.clock_now.now = 105.0
    backend.where = (500.0, 300.0)  # The user moved his mouse.
    with pytest.raises(desk.Stopped):
        run.key("Notes", "Tab")
    assert run.stopped
    with pytest.raises(desk.Stopped):
        run.key("Notes", "Tab")  # Stays stopped, nothing more is pressed.
    assert backend.calls.count(("key", "Tab")) == 1


def test_a_key_of_the_user_stops_the_run():
    backend = FakeBackend(idle=1000.0)
    run = make(backend)
    run.granted.add("Notes")
    run.clock_now.now = 100.0
    run.key("Notes", "Enter")
    run.clock_now.now = 110.0
    backend.idle = 3.0  # The user pressed a key 3 seconds ago, after Anka's act.
    with pytest.raises(desk.Stopped):
        run.key("Notes", "Enter")
    assert backend.calls.count(("key", "Enter")) == 1


def test_stop_is_at_once_and_pressed_nothing_more():
    backend = FakeBackend()
    run = make(backend)
    run.granted.add("Notes")
    run.stop()
    with pytest.raises(desk.Stopped):
        run.type_text("Notes", "hello")
    assert backend.calls == []


def test_a_password_field_is_never_typed_into():
    backend = FakeBackend(secure=True)
    run = make(backend)
    run.granted.add("Notes")
    with pytest.raises(desk.Refused):
        run.type_text("Notes", "secret")
    with pytest.raises(desk.Refused):
        run.key("Notes", "Enter")
    assert not [c for c in backend.calls if c[0] in ("type", "key")]
    # Looking is still allowed: a picture of a password field shows nothing that is typed.
    assert run.look("Notes")


def test_press_uses_accessibility_and_leaves_the_mouse_where_it_is():
    backend = FakeBackend(pointer=(40.0, 60.0))
    run = make(backend)
    run.granted.add("Notes")
    run.press("Notes", "New Tab")
    assert [c for c in backend.calls if c[0] in ("move", "click")] == []
    assert backend.where == (40.0, 60.0)
    assert run.events[-1]["kind"] == "press" and run.events[-1]["name"] == "New Tab"


def test_press_without_accessibility_and_without_a_yes_moves_nothing():
    backend = FakeBackend(ax=False)
    run = make(backend, answers=(False,))
    run.granted.add("Notes")
    with pytest.raises(desk.Refused):
        run.press("Notes", "Go", fallback_point=(200.0, 200.0))
    assert [c for c in backend.calls if c[0] in ("move", "click")] == []


def test_press_with_a_yes_clicks_and_puts_the_mouse_back():
    backend = FakeBackend(ax=False, pointer=(40.0, 60.0))
    run = make(backend, answers=(True, True))
    run.granted.add("Notes")
    run.press("Notes", "Go", fallback_point=(200.0, 210.0))
    moves = [c for c in backend.calls if c[0] == "move"]
    assert moves == [("move", 200.0, 210.0), ("move", 40.0, 60.0)]
    assert ("click", 200.0, 210.0, 1) in backend.calls
    assert backend.where == (40.0, 60.0)


def test_press_that_finds_nothing_says_so():
    run = make(FakeBackend(ax=False))
    run.granted.add("Notes")
    with pytest.raises(desk.Refused):
        run.press("Notes", "Missing")


def test_type_and_key_rules():
    backend = FakeBackend()
    run = make(backend)
    run.granted.add("Notes")
    with pytest.raises(desk.Refused):
        run.type_text("Notes", "")
    with pytest.raises(desk.Refused):
        run.key("Notes", "Delete")  # Not a key Anka presses by name.
    run.type_text("Notes", "hello")
    run.key("Notes", "Enter")
    assert "".join(c[1] for c in backend.calls if c[0] == "type") == "hello"
    assert ("key", "Enter") in backend.calls
    assert [e["text"] for e in run.events if e["kind"] == "type"] == ["hello"]


def test_events_of_the_run_keep_what_was_done_before_a_stop():
    backend = FakeBackend()
    run = make(backend, answers=(True,))
    run.granted.add("Notes")
    run.click("Notes", 30.0, 40.0, name="Done")
    run.clock_now.now = 200.0
    backend.where = (900.0, 900.0)
    with pytest.raises(desk.Stopped):
        run.click("Notes", 50.0, 50.0)
    assert [e["name"] for e in run.events] == ["Done"]
    assert set(run.events[0]) >= {"kind", "x", "y", "width", "height", "name", "text", "at"}


def test_mac_backend_says_why_it_is_not_there(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert desk_mac.available()


def test_mac_backend_passes_names_as_arguments_never_in_the_script(monkeypatch):
    seen = []

    def fake_run(args, **kwargs):
        seen.append(args)
        return SimpleNamespace(returncode=0, stdout="yes\n")

    monkeypatch.setattr(desk_mac.subprocess, "run", fake_run)
    backend = desk_mac.MacDesk.__new__(desk_mac.MacDesk)
    assert backend.ax_press("Notes", 'New"; do shell script "rm -rf ~"') is True
    args = seen[-1]
    assert args[:2] == [desk_mac.OSASCRIPT, "-e"]
    assert args[2] == desk_mac.PRESS and "do shell script" not in desk_mac.PRESS
    assert args[3:] == ["Notes", 'New"; do shell script "rm -rf ~"']


def test_mac_picture_is_the_program_window_only_in_the_own_folder(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(desk_mac.subprocess, "run", lambda args, **k: seen.append(args))
    backend = desk_mac.MacDesk.__new__(desk_mac.MacDesk)
    backend.folder = str(tmp_path)
    backend.count = 0
    monkeypatch.setattr(backend, "_window_id", lambda program: 4242)
    path = backend.picture("Notes")
    assert seen == [[desk_mac.SCREENCAPTURE, "-x", "-o", "-l", "4242", "-t", "png", path]]
    assert path.startswith(str(tmp_path))


def test_mac_takes_no_picture_when_the_window_cannot_be_found(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(desk_mac.subprocess, "run", lambda args, **k: seen.append(args))
    backend = desk_mac.MacDesk.__new__(desk_mac.MacDesk)
    backend.folder = str(tmp_path)
    backend.count = 0
    monkeypatch.setattr(backend, "_window_id", lambda program: 0)
    assert backend.picture("Notes") == ""
    assert seen == []  # Never the whole screen.


def test_console_sentences_for_the_desktop():
    assert plain_words.pick("let Anka use Notes") == ("desk_use", "Notes")
    assert plain_words.pick("Anka Notes uygulamasını kullanabilsin") == ("desk_use", "Notes")
    assert plain_words.pick("stop Anka's desktop") == ("desk_stop", "")
    assert plain_words.pick("masaüstünü kullanmayı bırak") == ("desk_stop", "")
    assert plain_words.pick("let me use the stop button in my code") is None


def test_console_use_then_press_with_a_stand_in(monkeypatch):
    backend = FakeBackend()
    monkeypatch.setattr(desk_mac, "available", lambda: "")
    monkeypatch.setattr(desk_mac, "MacDesk", lambda: backend)
    printed = []

    class Console:
        def print(self, text):
            printed.append(str(text))

    class Shell:
        console = Console()
        agent = SimpleNamespace(toolbox=SimpleNamespace(desk_run=None))

        async def _yes(self, question):
            return True

    shell = Shell()
    asyncio.run(desk_console.command(shell, "use Notes"))
    asyncio.run(desk_console.command(shell, "press New Tab in Notes"))
    assert "Notes" in shell._desk.granted
    assert shell.agent.toolbox.desk_run is shell._desk  # The model may now use the allowed program.
    assert ("ax_press", "Notes", "New Tab") in backend.calls
    assert printed[-1] == "Pressed New Tab in Notes."
    asyncio.run(desk_console.command(shell, "stop"))
    assert shell._desk is None and shell.agent.toolbox.desk_run is None
    assert ("close",) in backend.calls


def test_console_says_where_the_desktop_is_not_there(monkeypatch):
    monkeypatch.setattr(desk_mac, "available", lambda: "not here")

    class Shell:
        console = SimpleNamespace(print=lambda text: None)

    with pytest.raises(RuntimeError, match="not here"):
        asyncio.run(desk_console.command(Shell(), "use Notes"))


@pytest.mark.parametrize(
    "name",
    [
        "Send",
        "Delete",
        "Buy now",
        "Pay",
        "Publish",
        "Empty Trash",
        "Erase",
        "Submit",
        "Allow",
        "Senden",
        "Gönder",
        "Sil",
        "Çöpü boşalt",
    ],
)
def test_an_irreversible_press_is_never_made(name):
    backend = FakeBackend()
    run = make(backend)
    run.granted.add("Notes")
    with pytest.raises(desk.Refused):
        run.press("Notes", name)
    assert not [c for c in backend.calls if c[0] == "ax_press"]


def test_a_line_break_in_typed_text_is_refused_and_nothing_is_typed():
    backend = FakeBackend()
    run = make(backend)
    run.granted.add("Notes")
    with pytest.raises(desk.Refused):
        run.type_text("Notes", "hello\nworld")
    assert not [c for c in backend.calls if c[0] == "type"]


def test_typing_checks_the_user_again_for_each_character():
    backend = FakeBackend()
    run = make(backend)
    run.granted.add("Notes")
    run.clock_now.now = 100.0
    run.key("Notes", "Tab")
    run.clock_now.now = 101.0
    backend.idle = 0.5  # The user typed while Anka was typing.
    with pytest.raises(desk.Stopped):
        run.type_text("Notes", "abc")
    assert [c for c in backend.calls if c[0] == "type"] == []


def test_an_unknown_password_state_refuses_typing():
    backend = FakeBackend()
    backend.secure = (
        True  # Stands for "no clear answer": the mac backend reports unknown as secure.
    )
    run = make(backend)
    run.granted.add("Notes")
    with pytest.raises(desk.Refused):
        run.type_text("Notes", "a")


def test_a_click_asks_in_the_rules_themselves():
    backend = FakeBackend()
    run = make(backend, answers=(False,))
    run.granted.add("Notes")
    with pytest.raises(desk.Refused):
        run.click("Notes", 5.0, 5.0)
    assert ("click", 5.0, 5.0, 1) not in backend.calls
    assert len(run.asked) == 1 and "click" in run.asked[0]


def test_a_new_request_clears_the_stop_of_the_last_run():
    backend = FakeBackend()
    run = make(backend)
    run.granted.add("Notes")
    run.stop()
    run.begin("Notes")
    assert run.look("Notes")
    assert ("activate", "Notes") in backend.calls


def test_close_ends_the_run_for_good():
    backend = FakeBackend()
    run = make(backend)
    run.granted.add("Notes")
    run.close()
    assert ("close",) in backend.calls
    with pytest.raises(desk.Stopped):
        run.look("Notes")


def test_console_answers_one_question_only():
    run = make(answers=())
    desk_console._answer_once(run, True)
    assert run.ask("first?") is True
    assert run.ask("second?") is False


def _window(*things):
    """A front window of the stand-in with these things, given as (role, name, value, x, y)."""
    return [
        {"role": r, "name": n, "value": v, "x": x, "y": y, "width": 40.0, "height": 20.0}
        for r, n, v, x, y in things
    ]


def test_a_look_lists_numbered_things_in_reading_order():
    backend = FakeBackend()
    backend.things = _window(
        ("button", "Save", "", 300.0, 10.0),
        ("static text", "Title", "", 10.0, 10.0),
        ("text field", "Note", "hello", 10.0, 50.0),
    )
    run = make(backend)
    run.granted.add("Notes")
    text = run.use("Notes", "look")[0]
    lines = [line for line in text.splitlines() if line[:1].isdigit()]
    # Title and Save share a row (top to bottom, then left to right); Note is the row below.
    assert lines == [
        '1. static text "Title"',
        '2. button "Save"',
        '3. text field "Note" = "hello"',
    ]


def test_a_password_field_shows_no_value_and_long_names_are_cut():
    backend = FakeBackend()
    backend.things = [
        {
            "role": "password field",
            "name": "Password",
            "value": "s3cret",
            "secure": True,
            "x": 0.0,
            "y": 0.0,
            "width": 1.0,
            "height": 1.0,
        },
        {
            "role": "static text",
            "name": "x" * 200,
            "value": "",
            "x": 0.0,
            "y": 20.0,
            "width": 1.0,
            "height": 1.0,
        },
    ]
    run = make(backend)
    run.granted.add("Notes")
    text = run.use("Notes", "look")[0]
    assert "s3cret" not in text and "password field" in text
    assert "x" * 200 not in text and "..." in text


def test_a_long_window_lists_sixty_and_says_more():
    backend = FakeBackend()
    backend.things = _window(*[("button", f"B{i}", "", 0.0, float(i * 20)) for i in range(65)])
    run = make(backend)
    run.granted.add("Notes")
    text = run.use("Notes", "look")[0]
    assert text.count('button "B') == desk.LIST
    assert "5 more" in text


def test_press_needs_a_look_first_and_a_number_of_it():
    backend = FakeBackend()
    backend.things = _window(("button", "Save", "", 0.0, 0.0))
    run = make(backend)
    run.granted.add("Notes")
    with pytest.raises(desk.Refused, match="Look first"):
        run.use("Notes", "press", number=1)
    run.use("Notes", "look")
    with pytest.raises(desk.Refused, match="number"):
        run.use("Notes", "press")
    assert not [c for c in backend.calls if c[0] == "ax_press"]


def test_press_by_number_then_nothing_changed_when_the_list_is_the_same():
    backend = FakeBackend()
    backend.things = _window(("button", "Save", "", 0.0, 0.0), ("static text", "Hi", "", 0.0, 30.0))
    run = make(backend)
    run.granted.add("Notes")
    run.use("Notes", "look")
    said, _ = run.use("Notes", "press", number=1)
    assert ("ax_press", "Notes", "Save") in backend.calls
    assert said == "nothing changed"


def test_an_old_number_is_refused_with_the_new_list():
    backend = FakeBackend()
    backend.things = _window(("button", "Save", "", 0.0, 0.0))
    run = make(backend)
    run.granted.add("Notes")
    run.use("Notes", "look")
    backend.things = _window(("button", "Discard", "", 0.0, 0.0), ("button", "Save", "", 0.0, 40.0))
    with pytest.raises(desk.Refused, match="new list") as refused:
        run.use("Notes", "press", number=1)
    assert "Discard" in str(refused.value)
    assert not [c for c in backend.calls if c[0] == "ax_press"]


def test_a_changed_list_after_an_act_is_given_back():
    backend = FakeBackend()
    backend.things = _window(("button", "Open", "", 0.0, 0.0))
    run = make(backend)
    run.granted.add("Notes")
    run.use("Notes", "look")
    real_press = backend.ax_press

    def press_then_change(program, name):
        real_press(program, name)
        backend.things = _window(
            ("button", "Open", "", 0.0, 0.0), ("text field", "Find", "", 0.0, 40.0)
        )
        return True

    backend.ax_press = press_then_change
    said, _ = run.use("Notes", "press", number=1)
    assert "Find" in said and said != "nothing changed"


def test_a_password_field_is_never_typed_into_by_number():
    backend = FakeBackend()
    backend.things = [
        {
            "role": "password field",
            "name": "Password",
            "value": "",
            "secure": True,
            "x": 0.0,
            "y": 0.0,
            "width": 1.0,
            "height": 1.0,
        },
    ]
    run = make(backend)
    run.granted.add("Notes")
    run.use("Notes", "look")
    with pytest.raises(desk.Refused, match="password"):
        run.use("Notes", "type", number=1, text="abc")
    assert not [c for c in backend.calls if c[0] in ("type", "ax_focus")]


def test_typing_by_number_gives_the_field_focus_then_types():
    backend = FakeBackend()
    backend.things = _window(("text field", "Title", "", 0.0, 0.0))
    run = make(backend)
    run.granted.add("Notes")
    run.use("Notes", "look")
    run.use("Notes", "type", number=1, text="milk")
    names = [c for c in backend.calls if c[0] in ("ax_focus", "type")]
    assert names[0] == ("ax_focus", "Title")
    assert [c[1] for c in names[1:]] == list("milk")


def test_a_secret_or_a_key_is_never_typed(monkeypatch):
    backend = FakeBackend()
    run = make(backend)
    run.granted.add("Notes")
    monkeypatch.setattr(desk.hidden, "known_values", lambda: ["hunter2-saved"])
    with pytest.raises(desk.Refused, match="secret or a key"):
        run.type_text("Notes", "my hunter2-saved here")
    with pytest.raises(desk.Refused, match="secret or a key"):
        run.type_text("Notes", "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789")
    assert not [c for c in backend.calls if c[0] == "type"]


def test_scroll_is_a_page_key_and_moves_no_mouse():
    backend = FakeBackend()
    backend.things = _window(("static text", "Hi", "", 0.0, 0.0))
    run = make(backend)
    run.granted.add("Notes")
    run.use("Notes", "look")
    run.use("Notes", "scroll", key="down")
    assert ("key", "PageDown") in backend.calls
    assert not [c for c in backend.calls if c[0] == "move"]
    with pytest.raises(desk.Refused):
        run.use("Notes", "scroll", key="sideways")


def test_unknown_act_is_refused():
    run = make()
    run.granted.add("Notes")
    with pytest.raises(desk.Refused, match="act is one of"):
        run.use("Notes", "drag")


def test_finder_never_deletes_by_key(monkeypatch):
    backend = FakeBackend(front="Finder")
    backend.bundle = "com.apple.finder"
    run = make(backend)
    run.allow("Finder")
    run.use("Finder", "look")
    with pytest.raises(desk.Refused, match="Finder"):
        run.use("Finder", "key", key="Backspace")
    assert not [c for c in backend.calls if c[0] == "key"]


def test_a_program_is_refused_by_its_bundle_id_too():
    backend = FakeBackend(front="Notes")
    backend.bundle = "com.apple.Terminal"
    run = make(backend, answers=(True,))
    with pytest.raises(desk.Refused, match="never uses"):
        run.allow("Notes")
    assert run.granted == set() and run.asked == []


def test_an_id_that_cannot_be_read_is_refused():
    backend = FakeBackend()
    backend.bundle = ""
    run = make(backend, answers=(True,))
    with pytest.raises(desk.Refused, match="id"):
        run.allow("Notes")
    assert run.granted == set()


def test_a_model_that_reads_no_pictures_gets_none_and_none_is_taken():
    backend = FakeBackend()
    run = make(backend)
    run.pictures = False
    run.granted.add("Notes")
    assert run.look("Notes") == ""
    run.key("Notes", "Tab")
    assert not [c for c in backend.calls if c[0] == "picture"]


def test_the_picture_line_is_said_once_before_the_first_picture():
    backend = FakeBackend()
    run = make(backend)
    run.provider = "Example Provider"
    run.granted.add("Notes")
    run.look("Notes")
    assert "Example Provider" in run.notice
    run.notice = ""
    run.look("Notes")
    assert run.notice == ""


def test_mac_bundle_id_is_read_with_a_fixed_tool(monkeypatch):
    seen = []

    def fake(args, **kwargs):
        seen.append(args)
        return SimpleNamespace(returncode=0, stdout='"CFBundleIdentifier"="com.apple.Notes"\n')

    monkeypatch.setattr(desk_mac.subprocess, "run", fake)
    backend = desk_mac.MacDesk.__new__(desk_mac.MacDesk)
    assert backend.bundle_id("Notes") == "com.apple.Notes"
    assert seen[-1] == [desk_mac.LSAPPINFO, "info", "-only", "bundleid", "Notes"]


def test_one_sentence_starts_a_run_on_a_program_and_the_rest_is_the_request():
    assert plain_words.pick("open Notes and write a shopping list") == (
        "desk_open",
        "Notes\nwrite a shopping list",
    )
    assert plain_words.pick("Notes uygulamasını aç ve alışveriş listesi yaz") == (
        "desk_open",
        "Notes\nalışveriş listesi yaz",
    )
    assert plain_words.pick("stop Anka") == ("desk_stop", "")


@pytest.mark.parametrize(
    "sentence",
    [
        "open shop.html and change the title",
        "open the file and fix it",
        "open notes and write",  # A lower-case word is not a program's name.
        "let me open a PR and review it",
    ],
)
def test_a_sentence_about_a_file_or_a_plain_word_is_a_request(sentence):
    assert plain_words.pick(sentence) is None or plain_words.pick(sentence)[0] != "desk_open"


def _shell(yes_answer=True, toolbox=True):
    printed = []

    class Console:
        def print(self, text):
            printed.append(str(text))

    class Shell:
        console = Console()
        agent = SimpleNamespace(toolbox=SimpleNamespace(desk_run=None))
        questions = []

        async def _yes(self, question):
            self.questions.append(question)
            return yes_answer

    shell = Shell()
    shell.printed = printed
    return shell


def test_the_sentence_asks_once_for_the_program_then_hands_the_rest_on(monkeypatch):
    backend = FakeBackend()
    monkeypatch.setattr(desk_mac, "available", lambda: "")
    monkeypatch.setattr(desk_mac, "MacDesk", lambda: backend)
    shell = _shell(True)
    request = asyncio.run(desk_console.start(shell, "Notes", "write a shopping list"))
    assert len(shell.questions) == 1 and "Notes" in shell.questions[0]
    assert ("activate", "Notes") in backend.calls
    assert request.endswith("write a shopping list") and "use_program" in request
    assert "End with one line" in request


def test_a_no_to_the_sentence_runs_nothing(monkeypatch):
    backend = FakeBackend()
    monkeypatch.setattr(desk_mac, "available", lambda: "")
    monkeypatch.setattr(desk_mac, "MacDesk", lambda: backend)
    shell = _shell(False)
    with pytest.raises(RuntimeError, match="did not allow"):
        asyncio.run(desk_console.start(shell, "Notes", "write"))
    assert ("activate", "Notes") not in backend.calls


def test_a_terminal_sentence_is_refused_before_anyone_is_asked(monkeypatch):
    monkeypatch.setattr(desk_mac, "available", lambda: "")
    shell = _shell(True)
    with pytest.raises(RuntimeError, match="never uses"):
        asyncio.run(desk_console.start(shell, "Terminal", "run tests"))
    assert shell.questions == []


def test_a_new_sentence_clears_the_stop_of_the_last_run(monkeypatch):
    backend = FakeBackend()
    monkeypatch.setattr(desk_mac, "available", lambda: "")
    monkeypatch.setattr(desk_mac, "MacDesk", lambda: backend)
    shell = _shell(True)
    asyncio.run(desk_console.start(shell, "Notes", "one"))
    shell._desk.stop()
    asyncio.run(desk_console.start(shell, "Notes", "two"))
    assert shell._desk.stopped is False


def test_the_picture_folder_is_deleted_when_the_run_ends_and_at_exit(monkeypatch, tmp_path):
    from unittest import mock

    registered = []
    monkeypatch.setattr(desk_mac, "available", lambda: "")
    monkeypatch.setattr(desk_mac.atexit, "register", lambda fn: registered.append(fn))
    monkeypatch.setattr(desk_mac.ctypes, "CDLL", lambda name: mock.MagicMock())
    monkeypatch.setattr(desk_mac.tempfile, "mkdtemp", lambda prefix: str(tmp_path / "pics"))
    (tmp_path / "pics").mkdir()
    (tmp_path / "pics" / "look-1.png").write_bytes(b"x")
    backend = desk_mac.MacDesk()
    assert registered == [backend.close]  # Also when the console exits without an end.
    backend.close()
    assert not (tmp_path / "pics").exists()


def test_only_the_name_of_an_installed_program_is_one(monkeypatch, tmp_path):
    (tmp_path / "Notes.app").mkdir()
    monkeypatch.setattr(desk_mac, "APP_FOLDERS", (str(tmp_path), str(tmp_path / "none")))
    monkeypatch.setattr(desk_mac.sys, "platform", "darwin")
    seen = []

    def nothing(argv, **_kwargs):
        seen.append(argv)
        return SimpleNamespace(stdout="", returncode=0)

    monkeypatch.setattr(desk_mac.subprocess, "run", nothing)
    assert desk_mac.installed("notes") and not seen
    assert not desk_mac.installed("App.tsx") and seen
    assert not desk_mac.installed('A" || "') and len(seen) == 1
    monkeypatch.setattr(desk_mac.sys, "platform", "linux")
    assert not desk_mac.installed("notes")
