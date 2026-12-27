# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
# ruff: noqa: F811  (the console fixture is shared with test_console)
"""A plan waits on the screen: comments make it again, the go carries it out, Esc leaves it.

Nothing may change in the project before the go.
"""

import pytest

from anka.agent import plan_comments
from anka.protocols.messages import MessageRole
from tests.scripted import ScriptedGateway, call
from tests.unit.test_console import console_shell  # noqa: F401  (the console fixture)

PLAN = "1. read parse.py\n2. keep the old name\n3. test it\n"
REVISED = "1. read parse.py\n2. rename it instead\n3. test it\n"


def use(shell, *replies):
    gateway = ScriptedGateway(*replies)
    gateway.endpoints = ()
    shell.gateway = shell.agent.gateway = gateway
    return gateway


def in_plan_mode(request):
    """The mode note is put before the request in its own user message."""
    users = [item for item in request.messages if item.role is MessageRole.USER]
    return str(users[-1].content).startswith("[Plan mode is on")


def test_a_plan_turn_lists_its_steps_and_waits_without_a_question(console_shell):
    use(console_shell, PLAN)
    asked = []

    async def choose(title, *_args, **_kwargs):
        asked.append(title)

    console_shell.screen.choose_async = choose
    printed = console_shell.run("/plan fix the parser")
    assert asked == []  # No second question: the box takes the go or the comments.
    assert console_shell.open_plan is not None
    assert console_shell.open_plan.steps == ["read parse.py", "keep the old name", "test it"]
    assert printed.count("keep the old name") == 1  # The plan itself; not a second list.
    assert "Enter or go carries it out" in printed
    assert console_shell.state.mode == "plan"


def test_a_comment_on_a_step_makes_the_plan_again_in_plan_mode(console_shell):
    gateway = use(console_shell, PLAN, REVISED)
    console_shell.run("/plan fix the parser")
    printed = console_shell.run("2: rename it instead")
    assert "Making the plan again" in printed
    assert len(gateway.requests) == 2
    request = gateway.requests[1]
    assert in_plan_mode(request)
    assert 'Step 2: "rename it instead"' in request.messages[-1].content
    assert console_shell.open_plan.steps[1] == "rename it instead"
    assert console_shell.open_plan.comments == []  # Met by the new plan.
    assert console_shell.state.mode == "plan"


def test_a_comment_on_the_whole_plan_is_quoted_as_the_users_words(console_shell):
    gateway = use(console_shell, PLAN, PLAN)
    console_shell.run("/plan fix the parser")
    console_shell.run("keep it small, do not touch the tests")
    assert 'Whole plan: "keep it small, do not touch the tests"' in (
        gateway.requests[1].messages[-1].content
    )


def test_a_comment_on_a_step_that_is_not_there_is_refused_and_nothing_is_asked(console_shell):
    gateway = use(console_shell, PLAN)
    console_shell.run("/plan fix the parser")
    with pytest.raises(RuntimeError, match="There is no step 9"):
        console_shell.run("9: nope")
    assert len(gateway.requests) == 1 and console_shell.open_plan is not None


@pytest.mark.parametrize("word", ["", "go", "Go", "başla", "uygula"])
def test_the_go_carries_the_plan_out_in_the_mode_the_user_had(console_shell, word):
    console_shell.state.mode = "auto"
    gateway = use(console_shell, PLAN, "Done.")
    console_shell.run("/plan fix the parser")
    assert console_shell.state.mode == "plan"
    console_shell.run(word)
    assert console_shell.open_plan is None
    assert console_shell.state.mode == "auto"
    assert len(gateway.requests) == 2 and not in_plan_mode(gateway.requests[1])
    assert gateway.requests[1].messages[-1].content == "Carry out the plan."


def test_a_go_that_does_not_hold_for_the_plan_on_the_screen_carries_nothing_out(
    console_shell, monkeypatch
):
    gateway = use(console_shell, PLAN)
    console_shell.run("/plan fix the parser")
    monkeypatch.setattr(plan_comments.OpenPlan, "approve", lambda _self: None)
    with pytest.raises(RuntimeError, match="changed after your go"):
        console_shell.run("go")
    assert len(gateway.requests) == 1 and console_shell.state.mode == "plan"


def test_esc_leaves_the_plan_with_no_work_and_says_so(console_shell):
    gateway = use(console_shell, PLAN)
    console_shell.run("/plan fix the parser")
    console_shell.console.file.seek(0)
    console_shell.console.file.truncate()
    console_shell._plan_leave()
    printed = console_shell.console.file.getvalue()
    assert "Plan left. Nothing was changed." in printed
    assert console_shell.open_plan is None and console_shell.state.mode == "ask"
    assert len(gateway.requests) == 1


def test_a_mode_change_drops_the_plan_without_work(console_shell):
    gateway = use(console_shell, PLAN, "Sure.")
    console_shell.run("/plan fix the parser")
    console_shell.run("/mode ask")
    console_shell.run("go")  # Now only a sentence: the plan is gone.
    assert console_shell.open_plan is None
    assert all(not in_plan_mode(request) for request in gateway.requests[1:])


def test_an_empty_enter_without_a_plan_does_nothing(console_shell):
    gateway = use(console_shell, "should not be asked")
    console_shell.run("")
    assert gateway.requests == []


def test_nothing_changes_in_the_project_before_the_go(console_shell):
    project = console_shell.root_path
    gateway = use(
        console_shell,
        [call("write_file", path="new.py", content="x = 1")],
        "1. create new.py\n",
        call("write_file", path="other.py", content="y = 2"),
        "1. create new.py and other.py\n",
    )
    console_shell.run("/plan add two files")
    console_shell.run("1: name them better")
    assert not (project / "new.py").exists() and not (project / "other.py").exists()
    assert any("plan mode" in item for item in gateway.results())
    assert console_shell.state.mode == "plan"
