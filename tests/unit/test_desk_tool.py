# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The use_program tool: offered only to a user who is there and has allowed a program, never unattended."""

import asyncio

import pytest

from anka.agent import AgentEvents, desk, desk_mac
from anka.agent.events import Decision
from anka.agent.tools import UNATTENDED, Toolbox, ToolError, TurnContext
from anka.execution.checkpoint import CheckpointStore


class Answer(AgentEvents):
    async def approve(self, request):
        return Decision(allowed=True)


class Screen:
    """The same methods as the Mac backend, kept in plain fields."""

    def __init__(self):
        self.things = [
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
        self.pressed = []
        self.pictures = []

    def frontmost(self):
        return "Notes"

    def picture(self, program):
        self.pictures.append(program)
        return "/tmp/look.png"

    def pointer(self):
        return (5.0, 5.0)

    def elements(self, program):
        return [dict(item) for item in self.things]

    def ax_press(self, program, name):
        self.pressed.append(name)
        return True

    def ax_focus(self, program, name):
        return True

    def bundle_id(self, program):
        return "com.apple.Notes"

    def focused_secure(self):
        return False

    def idle_seconds(self):
        return 1000.0

    def activate(self, program):
        pass

    def close(self):
        pass

    def move(self, x, y):
        pass

    def click(self, x, y, count=1):
        pass

    def key(self, name):
        pass

    def type_text(self, text):
        pass


def _turn(root, mode="auto"):
    return TurnContext(mode, CheckpointStore(root, root.parent / "state").begin("test"))


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setattr(desk_mac, "available", lambda: "")
    root = tmp_path / "project"
    root.mkdir()
    toolbox = Toolbox(root, Answer())
    toolbox.desk_run = desk.Desk(Screen(), ask=lambda q: True, pictures=True)
    toolbox.desk_run.granted.add("Notes")
    return toolbox


def test_use_program_is_offered_only_when_a_program_is_allowed(box, tmp_path):
    box.desk_run.granted.clear()
    assert "use_program" not in [s["name"] for s in box.catalog]
    box.desk_run.granted.clear()
    assert "use_program" not in [s["name"] for s in box.catalog]
    box.desk_run.granted.add("Notes")
    assert "use_program" in [s["name"] for s in box.catalog]


def test_use_program_is_never_offered_unattended_or_to_a_helper_or_when_nobody_is_there(box):
    box.desk_run.unattended = True
    assert not box.can_desk()
    box.desk_run.unattended = False
    box.nobody_there = True
    assert not box.can_desk()
    box.nobody_there = False
    box.only = {"read_file"}
    assert not box.can_desk()


def test_use_program_is_not_offered_on_other_systems(box, monkeypatch):
    monkeypatch.setattr(desk_mac, "available", lambda: "not here")
    assert not box.can_desk()


def test_look_gives_the_numbered_list_and_a_picture_only_to_a_model_that_reads_them(box, tmp_path):
    turn = _turn(tmp_path / "project")
    outcome = asyncio.run(box._use_program({"program": "Notes", "act": "look"}, turn))
    assert '1. button "Save"' in outcome.content
    assert outcome.images == []  # The look needs no picture; a picture is taken for acts only.
    outcome = asyncio.run(box._use_program({"program": "Notes", "act": "press", "number": 1}, turn))
    assert outcome.images == ["/tmp/look.png"]
    box.model_blind = True
    outcome = asyncio.run(box._use_program({"program": "Notes", "act": "press", "number": 1}, turn))
    assert outcome.images == []


def test_a_press_by_number_is_done_and_a_refused_one_is_said(box, tmp_path):
    turn = _turn(tmp_path / "project")
    asyncio.run(box._use_program({"program": "Notes", "act": "look"}, turn))
    done = asyncio.run(box._use_program({"program": "Notes", "act": "press", "number": 1}, turn))
    assert done.content.endswith("nothing changed")  # The picture line comes first, once.
    assert box.desk_run.backend.pressed == ["Save"]
    refused = asyncio.run(box._use_program({"program": "Terminal", "act": "look"}, turn))
    assert refused.failed


def test_unattended_work_gets_no_desk_act(box, tmp_path):
    turn = _turn(tmp_path / "project", mode=UNATTENDED)
    with pytest.raises(ToolError):
        asyncio.run(box._use_program({"program": "Notes", "act": "look"}, turn))


def test_the_picture_line_is_said_once(box, tmp_path):
    turn = _turn(tmp_path / "project")
    asyncio.run(box._use_program({"program": "Notes", "act": "look"}, turn))
    first = asyncio.run(box._use_program({"program": "Notes", "act": "key", "key": "Tab"}, turn))
    second = asyncio.run(box._use_program({"program": "Notes", "act": "key", "key": "Tab"}, turn))
    assert "provider" in first.content and "provider" not in second.content


def test_closing_the_conversation_ends_the_desk_run(box, tmp_path):
    run = box.desk_run
    box.close()
    assert box.desk_run is None and run.stopped
