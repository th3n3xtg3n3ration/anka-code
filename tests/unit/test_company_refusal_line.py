# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A company refusal is said once per turn: only when a company rule really refuses the action.

These go through the real Toolbox and policy. Only the company layer is made by hand (the reader
of the rules folder is replaced); the user's own rules and the calls are the real ones.
"""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from anka.agent.events import AgentEvents
from anka.agent.policy import policy_from
from anka.agent.tools import UNATTENDED, Toolbox, TurnContext
from anka.company import rules as company_rules
from anka.company.rules import Layer, Rules
from anka.execution.parking import ParkRequested


class Events(AgentEvents):
    def __init__(self):
        self.lines = []

    def company(self, text):
        self.lines.append(text)


@pytest.fixture
def box(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    layer = Layer(
        "company", Rules.model_validate({"deny": ["edit:secret.txt"], "ask": ["edit:asked.txt"]})
    )
    monkeypatch.setattr(company_rules, "layers_for_run", lambda *a, **k: ([layer], []))
    events = Events()
    toolbox = Toolbox(root, events)
    toolbox.policy = policy_from(
        SimpleNamespace(
            # As narrow() adds a layer: the company's rules join the user's own lists.
            permissions=SimpleNamespace(
                allow=[], deny=["edit:mine.txt", "edit:secret.txt"], ask=["edit:asked.txt"]
            ),
            project_permissions=SimpleNamespace(allow=[], deny=[], ask=[], ignored=[]),
            never_write=[],
        )
    )
    toolbox.events_seen = events
    return toolbox


def _turn(mode=UNATTENDED):
    return TurnContext(mode=mode, checkpoint=Mock())


def _write(path, text="x"):
    return {"name": "write_file", "arguments": {"path": path, "content": text}}


async def test_a_company_deny_is_said_once_with_the_company_sentence(box):
    turn = _turn()
    first = await box._call(_write("secret.txt"), turn)
    second = await box._call(_write("secret.txt"), turn)
    assert first.failed and second.failed
    assert box.events_seen.lines == ["Your company's rules do not allow this: edit:secret.txt"]


async def test_a_personal_deny_is_refused_but_not_called_a_company_refusal(box):
    outcome = await box._call(_write("mine.txt"), _turn())
    assert outcome.failed
    assert box.events_seen.lines == []


async def test_a_company_ask_that_a_grant_lets_through_is_not_a_refusal(box):
    box.grant = lambda refusal: True
    outcome = await box._call(_write("asked.txt"), _turn())
    assert not outcome.failed
    assert box.events_seen.lines == []


async def test_a_company_ask_that_parks_the_run_is_not_a_refusal(box):
    box.park_unattended = True
    with pytest.raises(ParkRequested):
        await box._call(_write("asked.txt"), _turn())
    assert box.events_seen.lines == []


async def test_a_company_ask_with_no_grant_and_no_park_is_a_refusal_said_once(box):
    box.park_unattended = False
    turn = _turn()
    first = await box._call(_write("asked.txt"), turn)
    second = await box._call(_write("asked.txt"), turn)
    assert first.failed and second.failed
    assert box.events_seen.lines == ["Your company's rules do not allow this: edit:asked.txt"]


def test_the_window_turns_the_company_update_into_one_company_event():
    from anka.desktop import api

    seen = []
    owner = SimpleNamespace(_emit=lambda event: seen.append(event))
    api.Api._update(
        owner,
        "conv-1",
        {
            "sessionUpdate": "agent_thought_chunk",
            "content": {"type": "text", "text": "rule\n"},
            "_meta": {"anka/company": "rule"},
        },
    )
    assert seen == [{"type": "company", "conversation": "conv-1", "text": "rule"}]


def test_a_model_the_company_bars_is_said_as_the_company_sentence():
    # The router raises ModelRefused when the company's list bars every model; the engine says it once.
    from anka.company import rules as company_rules

    error = company_rules.ModelRefused("gpt-image-1")
    assert isinstance(error, RuntimeError) and error.model == "gpt-image-1"
    package = Path(company_rules.__file__).parent.parent
    source = (package / "agent" / "engine.py").read_text(encoding="utf-8")
    assert "except company_rules.ModelRefused as exc:" in source
    assert "Your company's rules do not allow this: {what}" in source
