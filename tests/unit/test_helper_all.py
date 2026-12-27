# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/helper all: one question to every helper, read only, four at a time; a failing helper stops
only itself; Esc keeps what was answered; the joint answer treats the answers as data."""

import asyncio

import pytest

from anka.cli import helper_all, helper_words
from anka.cli.helper_all import DONE, FAILED, STOPPED, Answer
from tests.scripted import MODEL, ScriptedGateway
from tests.unit.test_agent import Recorder, project  # noqa: F401

HELPERS = {"reviewer": "Reviewer. ", "okur": "Okur. ", "docs": "Docs. "}


def write_helpers(root):
    folder = root / ".anka" / "agents"
    folder.mkdir(parents=True, exist_ok=True)
    for name in HELPERS:
        text = f"---\nname: {name}\ndescription: Helps with {name}\n---\nYou are {name}. Answer.\n"
        (folder / f"{name}.md").write_text(text, encoding="utf-8")


class Helpers(ScriptedGateway):
    """Each helper answers its own text; a text that is an exception raises it; the joint answer
    is the given one. ``hold`` names helpers that wait until they are cancelled."""

    def __init__(self, answers, joint="Joint line.", hold=(), **kwargs):
        super().__init__(**kwargs)
        self.answers, self.joint, self.hold = answers, joint, set(hold)

    async def execute_request(self, request):
        if request.system_prompt == helper_all.JOINT_PROMPT:
            self.requests.append(request)
            self.replies = [self.joint]
            return await super().execute_request(request)
        name = next(name for name in HELPERS if f"You are {name}." in request.system_prompt)
        self.requests.append(request)
        if name in self.hold:
            await asyncio.Event().wait()
        answer = self.answers[name]
        self.replies = [answer]
        return await super().execute_request(request)


async def run(root, gateway, names, budget=3.0, sink=None):
    sink = [] if sink is None else sink
    await helper_all.ask_all(root, names, "what do you know?", gateway, MODEL, budget, sink)
    return sink


def states(sink):
    return {answer.name: answer.state for answer in sink}


async def test_every_helper_answers_once_and_none_is_changed(project):  # noqa: F811
    write_helpers(project)
    gateway = Helpers({"reviewer": "R says yes", "okur": "O says yes", "docs": "D says no"})
    sink = await run(project, gateway, list(HELPERS))
    assert states(sink) == {"reviewer": DONE, "okur": DONE, "docs": DONE}
    helper_calls = [r for r in gateway.requests if r.system_prompt != helper_all.JOINT_PROMPT]
    asked = {
        name for r in helper_calls for name in HELPERS if f"You are {name}." in r.system_prompt
    }
    assert asked == set(HELPERS)
    for request in helper_calls:  # Read tools only: no task and no note can change a helper.
        assert {tool["name"] for tool in request.tools} <= {
            "list_files",
            "read_file",
            "search",
            "code_map",
        }
    joint = await helper_all.joint(gateway, MODEL, "what do you know?", sink)
    assert joint == "Joint line."
    prompt = gateway.requests[-1].messages[0].content
    assert '<answer name="docs">D says no</answer>' in prompt


async def test_a_failing_helper_does_not_end_the_others(project):  # noqa: F811
    write_helpers(project)
    gateway = Helpers({"reviewer": "R", "okur": RuntimeError("the budget is used up"), "docs": "D"})
    sink = await run(project, gateway, list(HELPERS))
    assert states(sink) == {"reviewer": DONE, "okur": FAILED, "docs": DONE}
    assert [a.text for a in sink if a.state == FAILED] == ["the budget is used up"]


async def test_esc_keeps_what_was_answered_and_marks_the_rest_stopped(project):  # noqa: F811
    write_helpers(project)
    gateway = Helpers({"reviewer": "R", "okur": "O", "docs": "D"}, hold=["okur"])
    sink = []
    task = asyncio.ensure_future(run(project, gateway, list(HELPERS), sink=sink))
    while len(sink) < 2:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert states(sink)["okur"] == STOPPED
    assert {n: s for n, s in states(sink).items() if n != "okur"} == {
        "reviewer": DONE,
        "docs": DONE,
    }


async def test_no_more_than_four_run_at_once(project):  # noqa: F811
    names = [f"h{i}" for i in range(6)]
    (project / ".anka" / "agents").mkdir(parents=True, exist_ok=True)
    for name in names:
        text = f"---\nname: {name}\ndescription: d\n---\nYou are {name}.\n"
        (project / ".anka" / "agents" / f"{name}.md").write_text(text, encoding="utf-8")
    gauge = {"now": 0, "most": 0}

    class Gauge(ScriptedGateway):
        async def execute_request(self, request):
            gauge["now"] += 1
            gauge["most"] = max(gauge["most"], gauge["now"])
            for _ in range(20):  # Let the others start while this one is still going.
                await asyncio.sleep(0)
            gauge["now"] -= 1
            self.replies = ["x"]
            return await super().execute_request(request)

    write_helpers(project)
    await helper_all.ask_all(project, names, "q", Gauge(), MODEL, 6.0, [])
    assert gauge["most"] == helper_all.MAX_AT_ONCE


def test_the_budget_is_split_over_the_helpers():
    assert helper_all.share(3.0, 3) == pytest.approx(1.0)
    assert helper_all.share(1.0, 0) == 1.0


def test_a_folded_line_has_its_mark_and_state():
    line = helper_all.line(Answer("okur", DONE, "a" * 200))
    assert line.startswith("✓ done  ") and line.endswith("…")
    assert helper_all.line(Answer("okur", FAILED, "no budget")).startswith("✗ failed")
    assert helper_all.line(Answer("okur", STOPPED, "")).startswith("■ stopped")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "ask all helpers: what do you know about payments?",
            ("helper_all", "what do you know about payments?"),
        ),
        (
            "bütün yardımcılara sor: ödemeler hakkında ne biliyorsunuz",
            ("helper_all", "ödemeler hakkında ne biliyorsunuz"),
        ),
        ("ask all helpers:", None),  # no question: a normal request
        ("ask the helper function what it does", None),
    ],
)
def test_the_plain_sentence_for_ask_all(text, expected):
    assert helper_words.pick(text, ["reviewer"]) == expected
