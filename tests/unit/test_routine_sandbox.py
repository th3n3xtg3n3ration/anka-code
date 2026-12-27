# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""For a few hours, every command in the sandbox": routine, only in the sandbox, and time left shown.

Who could abuse it: a model (it never answers; the grant follows only the user's choice), a command
that a project's files or a page brings (a full access command is always asked, and a command
/undo cannot take back is never covered), a clock set forward or back (the time is counted with
the same rule as the other trusts), and a deny rule of the user (it still refuses first).
"""

import pytest

from anka.agent import permissions
from anka.agent.events import AgentEvents, Decision
from anka.agent.permissions import SANDBOX_RULE, Permissions
from anka.agent.tools import Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore
from anka.execution.isolation import commands_isolated

HOURS = 4 * 3600
needs_commands = pytest.mark.skipif(not commands_isolated(), reason="no sandbox for commands")


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class Answers(AgentEvents):
    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []
        self.notes = []

    async def approve(self, request):
        self.asked.append(request)
        return self.answers.pop(0) if self.answers else Decision(False, reason="no answer")

    def notice(self, text):
        self.notes.append(text)


@pytest.fixture
def clock(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    fake = Clock(2_000_000.0)
    monkeypatch.setattr(permissions, "clock", fake)
    return fake


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    return root


def turn_for(root):
    return TurnContext("ask", CheckpointStore(root, root.parent / "state").begin("t"))


def test_a_few_hours_last_four_hours(clock, project):
    Permissions(project).grant(SANDBOX_RULE, "hours")
    clock.now += HOURS - 1
    assert Permissions(project).allows(SANDBOX_RULE)
    clock.now += 2
    assert not Permissions(project).allows(SANDBOX_RULE)


def test_the_time_left_is_known_for_the_notice(clock, project):
    Permissions(project).grant(SANDBOX_RULE, "hours")
    clock.now += 3600
    assert Permissions(project).remaining(SANDBOX_RULE) == HOURS - 3600


def test_the_routine_grant_is_for_this_project_only(clock, project, tmp_path):
    Permissions(project).grant(SANDBOX_RULE, "hours")
    other = tmp_path / "other"
    other.mkdir()
    assert not Permissions(other).allows(SANDBOX_RULE)


@needs_commands
async def test_the_question_offers_the_routine_answer_for_a_sandbox_write(clock, project):
    events = Answers(Decision(False, reason="not now"))
    box = Toolbox(project, events)
    outcome = await box.call(
        {"name": "run_command", "arguments": {"command": "echo hi", "access": "write"}},
        turn_for(project),
    )
    assert outcome.failed or outcome.declined
    assert events.asked and events.asked[0].wide == SANDBOX_RULE


@needs_commands
async def test_a_yes_for_the_routine_answer_keeps_it_for_the_hours_and_skips_the_next_question(
    clock, project
):
    events = Answers(Decision(True, wide=True))
    box = Toolbox(project, events)
    await box.call(
        {"name": "run_command", "arguments": {"command": "echo hi", "access": "write"}},
        turn_for(project),
    )
    assert Permissions(project).allows(SANDBOX_RULE)
    await box.call(
        {"name": "run_command", "arguments": {"command": "echo again", "access": "write"}},
        turn_for(project),
    )
    assert len(events.asked) == 1  # The second one needs no question.
    assert any("more minutes" in note for note in events.notes)


async def test_a_full_access_command_is_asked_even_with_the_routine_rule(clock, project):
    Permissions(project).grant(SANDBOX_RULE, "hours")
    events = Answers(Decision(False, reason="no"))
    box = Toolbox(project, events)
    await box.call(
        {"name": "run_command", "arguments": {"command": "echo hi", "access": "full"}},
        turn_for(project),
    )
    assert events.asked and events.asked[0].wide == ""  # Full access offers no routine answer.


async def test_a_command_that_cannot_be_taken_back_is_asked_each_time(clock, project):
    events = Answers(Decision(False, reason="no"))
    box = Toolbox(project, events)
    await box.call(
        {"name": "run_command", "arguments": {"command": "git reset --hard", "access": "write"}},
        turn_for(project),
    )
    assert events.asked and events.asked[0].wide == "" and events.asked[0].remember is False


@needs_commands
async def test_after_the_hours_the_question_comes_back(clock, project):
    Permissions(project).grant(SANDBOX_RULE, "hours")
    clock.now += HOURS + 1
    events = Answers(Decision(False, reason="no"))
    box = Toolbox(project, events)
    await box.call(
        {"name": "run_command", "arguments": {"command": "echo hi", "access": "write"}},
        turn_for(project),
    )
    assert events.asked and events.asked[0].wide == SANDBOX_RULE


def test_a_routine_rule_is_not_taken_by_a_clock_set_back(clock, project):
    start = clock.now
    Permissions(project).grant(SANDBOX_RULE, "hours")
    clock.now = start + HOURS + 1
    assert not Permissions(project).allows(SANDBOX_RULE)
    clock.now = start  # Set back: the time already seen still counts.
    assert not Permissions(project).allows(SANDBOX_RULE)
