# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Anka's pointer on the desktop: its glide, its ring, and the helper that goes with the run."""

import json

import pytest

from anka.agent import desk, desk_pointer


class Pipe:
    def __init__(self, broken=False):
        self.lines = []
        self.closed = False
        self.broken = broken

    def write(self, text):
        if self.broken:
            raise BrokenPipeError()
        self.lines.append(text)

    def flush(self):
        pass

    def close(self):
        self.closed = True


class Helper:
    def __init__(self, wait_fails=False, broken=False):
        self.stdin = Pipe(broken)
        self.waited = 0
        self.killed = False
        self.wait_fails = wait_fails

    def wait(self, timeout=None):
        self.waited += 1
        if self.wait_fails:
            raise RuntimeError("still running")

    def kill(self):
        self.killed = True


def _ops(helper):
    return [json.loads(text) for text in helper.stdin.lines]


def test_a_glide_is_a_short_path_that_ends_at_the_target():
    points = desk_pointer.steps(0.0, 0.0, 120.0, 60.0)
    assert len(points) == desk_pointer.GLIDE_STEPS
    assert points[-1] == (120.0, 60.0)
    assert points[0][0] < points[1][0]  # Moving on, not jumping.


def test_a_step_is_one_json_line_and_a_name_is_cut_to_a_label():
    text = desk_pointer.line("move", x=1.0, y=2.0, name="x" * 300)
    assert text.endswith("\n")
    parsed = json.loads(text)
    assert parsed["op"] == "move" and len(parsed["name"]) == desk_pointer.NAME_CUT


def test_the_pointer_is_not_shown_where_it_cannot_be(monkeypatch):
    monkeypatch.setattr(desk_pointer.sys, "platform", "linux")
    assert desk_pointer.available()
    monkeypatch.setattr(desk_pointer.sys, "platform", "darwin")
    monkeypatch.setattr(desk_pointer.importlib.util, "find_spec", lambda name: None)
    assert "desktop extra" in desk_pointer.available()


def test_without_the_pointer_nothing_is_started_and_one_line_says_so(monkeypatch):
    started = []
    pointer = desk_pointer.Pointer(spawn=lambda: started.append(1))
    monkeypatch.setattr(desk_pointer, "available", lambda: "not shown here")
    assert pointer.start() is False
    assert pointer.note == "not shown here" and started == []


def test_the_glide_moves_in_steps_and_the_ring_follows(monkeypatch):
    helper = Helper()
    slept = []
    pointer = desk_pointer.Pointer(spawn=lambda: helper, sleep=slept.append)
    monkeypatch.setattr(desk_pointer, "available", lambda: "")
    assert pointer.start()
    pointer.glide(50.0, 40.0, "Save")
    pointer.ring(50.0, 40.0)
    ops = _ops(helper)
    moves = [op for op in ops if op["op"] == "move"]
    assert len(moves) == desk_pointer.GLIDE_STEPS
    assert (moves[-1]["x"], moves[-1]["y"], moves[-1]["name"]) == (50.0, 40.0, "Save")
    assert len(slept) == desk_pointer.GLIDE_STEPS
    assert ops[-1]["op"] == "ring"


def test_reduced_motion_jumps_and_does_not_glide(monkeypatch):
    helper = Helper()
    slept = []
    pointer = desk_pointer.Pointer(reduced=True, spawn=lambda: helper, sleep=slept.append)
    monkeypatch.setattr(desk_pointer, "available", lambda: "")
    pointer.start()
    pointer.glide(9.0, 9.0, "Save")
    assert len(_ops(helper)) == 1 and slept == []


def test_the_run_end_asks_the_helper_to_quit_and_closes_its_input(monkeypatch):
    helper = Helper()
    pointer = desk_pointer.Pointer(spawn=lambda: helper)
    monkeypatch.setattr(desk_pointer, "available", lambda: "")
    pointer.start()
    pointer.end()
    assert _ops(helper)[-1] == {"op": "quit"}
    assert helper.stdin.closed and helper.waited == 1 and not helper.killed


def test_a_helper_that_does_not_quit_is_ended(monkeypatch):
    helper = Helper(wait_fails=True)
    pointer = desk_pointer.Pointer(spawn=lambda: helper)
    monkeypatch.setattr(desk_pointer, "available", lambda: "")
    pointer.start()
    pointer.end()
    assert helper.killed


def test_a_helper_that_has_gone_does_not_stop_the_acts(monkeypatch):
    helper = Helper(broken=True)
    pointer = desk_pointer.Pointer(spawn=lambda: helper, sleep=lambda s: None)
    monkeypatch.setattr(desk_pointer, "available", lambda: "")
    pointer.start()
    pointer.glide(1.0, 1.0, "a")  # No error; the pointer is simply gone.
    assert pointer.proc is None


class Hand:
    """Records what the run did with the pointer, in order."""

    def __init__(self):
        self.calls = []

    def glide(self, x, y, name=""):
        self.calls.append(("glide", name))

    def ring(self, x, y):
        self.calls.append(("ring",))

    def end(self):
        self.calls.append(("end",))


def test_a_press_glides_to_the_thing_first_and_rings_after(monkeypatch):
    backend = type("B", (), {})()
    calls = []
    backend.frontmost = lambda: "Notes"
    backend.pointer = lambda: (0.0, 0.0)
    backend.idle_seconds = lambda: 1000.0
    backend.picture = lambda program="": ""
    backend.focused_secure = lambda: False
    backend.ax_press = lambda program, name: calls.append(("press", name)) or True
    backend.elements = lambda program: [
        {
            "role": "button",
            "name": "Save",
            "value": "",
            "x": 0.0,
            "y": 0.0,
            "width": 10.0,
            "height": 10.0,
        }
    ]
    backend.bundle_id = lambda program: "com.apple.Notes"
    backend.activate = lambda program: None
    backend.close = lambda: None
    hand = Hand()
    run = desk.Desk(
        backend, ask=lambda q: True, clock=lambda: 100.0, sleep=lambda s: None, pictures=False
    )
    run.hand = hand
    run.granted.add("Notes")
    run.use("Notes", "look")
    run.use("Notes", "press", number=1)
    assert hand.calls == [("glide", "Save"), ("ring",)]
    assert calls == [("press", "Save")]
    run.close()
    assert hand.calls[-1] == ("end",)


def test_a_press_that_is_never_made_does_not_glide(monkeypatch):
    hand = Hand()
    backend = type("B", (), {})()
    backend.frontmost = lambda: "Notes"
    backend.pointer = lambda: (0.0, 0.0)
    backend.idle_seconds = lambda: 1000.0
    backend.picture = lambda program="": ""
    backend.focused_secure = lambda: False
    backend.ax_press = lambda program, name: True
    backend.elements = lambda program: [
        {
            "role": "button",
            "name": "Delete",
            "value": "",
            "x": 0.0,
            "y": 0.0,
            "width": 10.0,
            "height": 10.0,
        }
    ]
    backend.bundle_id = lambda program: "com.apple.Notes"
    backend.activate = lambda program: None
    backend.close = lambda: None
    run = desk.Desk(
        backend, ask=lambda q: True, clock=lambda: 100.0, sleep=lambda s: None, pictures=False
    )
    run.hand = hand
    run.granted.add("Notes")
    run.use("Notes", "look")
    with pytest.raises(desk.Refused):
        run.use("Notes", "press", number=1)
    assert hand.calls == []


def _run_with_pointer(monkeypatch, helpers):
    """A run whose pointer is a fake helper: each start takes the next one from the list."""
    monkeypatch.setattr(desk_pointer, "available", lambda: "")
    pointer = desk_pointer.Pointer(spawn=lambda: helpers.pop(0), sleep=lambda s: None)
    backend = type("B", (), {})()
    backend.frontmost = lambda: "Notes"
    backend.pointer = lambda: (0.0, 0.0)
    backend.idle_seconds = lambda: 1000.0
    backend.picture = lambda program="": ""
    backend.focused_secure = lambda: False
    backend.activate = lambda program: None
    backend.close = lambda: None
    run = desk.Desk(
        backend, ask=lambda q: True, clock=lambda: 100.0, sleep=lambda s: None, pictures=False
    )
    run.hand = pointer
    run.granted.add("Notes")
    return run, pointer


def test_stop_takes_the_pointer_away_and_the_next_run_shows_it_again(monkeypatch):
    first, second = Helper(), Helper()
    run, pointer = _run_with_pointer(monkeypatch, [first, second])
    assert pointer.start()
    run.stop()
    assert _ops(first)[-1] == {"op": "quit"} and pointer.proc is None
    run.begin("Notes")
    assert pointer.proc is second  # A new helper for the new request.


def test_the_user_moving_the_mouse_takes_the_pointer_away(monkeypatch):
    helper = Helper()
    run, pointer = _run_with_pointer(monkeypatch, [helper])
    assert pointer.start()
    run.expected = (0.0, 0.0)
    run.backend.pointer = lambda: (500.0, 500.0)  # The user moved the mouse.
    run.acted_at = 99.0
    with pytest.raises(desk.Stopped):
        run._check("Notes", "look")
    assert _ops(helper)[-1] == {"op": "quit"}
