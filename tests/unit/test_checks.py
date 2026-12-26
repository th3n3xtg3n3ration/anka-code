# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What Anka checks beyond passing tests, and what it leaves out of requests."""

import subprocess

import pytest

from anka.agent import checks
from anka.agent.checks import LAX_TESTS, second_look
from anka.agent.engine import KEPT_RESULT_CHARS, LEAVE_OUT_CHARS, RECENT_STEPS
from anka.agent.skills import find_skills
from anka.agent.usages import users_of
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.changes import FileChange
from anka.execution.validation import ValidationReport, ValidationStatus, WorkspaceValidator
from anka.protocols.messages import MessageRole
from anka.workspace import config_root
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import make, needs_commands, needs_sandbox

REAL = "from m import sign\n\n\ndef test_sign():\n    assert sign(-2) == -1\n"
LAX = "from m import sign\n\n\ndef test_sign():\n    assert sign(2) == 1\n"
FIX = call("edit_file", path="m.py", old_text="return 1", new_text="return 1 if x > 0 else -1")


@pytest.fixture
def signs(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "m.py").write_text("def sign(x):\n    return 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def write_test(text):
    return call("write_file", path="test_m.py", content=text)


def recorded(events):
    proofs = []
    events.proof = proofs.append
    return proofs


@needs_sandbox
async def test_a_test_that_needs_the_change_is_a_proof(signs):
    agent, gateway, events = make(
        signs, [FIX, write_test(REAL)], "Done.", "Zero is negative here.", validate=True
    )
    proofs = recorded(events)
    await agent.run("fix sign", model=MODEL, mode="auto")
    assert proofs == [True] and len(gateway.requests) == 3
    # No test says what the sign of zero is.
    assert "`return 1 if x >= 0 else -1`" in gateway.requests[2].messages[-1].content


@needs_sandbox
async def test_a_test_that_proves_nothing_is_sent_back_once(signs):
    better = [call("read_file", path="test_m.py"), write_test(REAL)]
    agent, gateway, events = make(
        signs, [FIX, write_test(LAX)], "Done.", better, "Better.", validate=True
    )
    proofs = recorded(events)
    report = await agent.run("fix sign", model=MODEL, mode="auto")
    assert report.text == "Better." and proofs == [True]  # What holds at the end, said once.
    assert LAX_TESTS in [item.content for item in gateway.requests[2].messages]
    # The model may insist, for example because it only refactored.
    (signs / "m.py").write_text("def sign(x):\n    return 1\n", encoding="utf-8")
    first = [call("read_file", path="m.py"), call("read_file", path="test_m.py"), FIX]
    agent, _gateway, events = make(
        signs, [*first, write_test(LAX)], "Done.", "As meant.", validate=True
    )
    proofs = recorded(events)
    await agent.run("fix sign", model=MODEL, mode="auto")
    assert proofs == [False]
    agent, gateway, _events = make(
        signs, [call("read_file", path="test_m.py"), write_test(LAX)], "Fine.", validate=True
    )
    await agent.run("refactor", model=MODEL, mode="auto")
    assert len(gateway.requests) == 2  # Only a test changed, so there is nothing to prove.


@needs_sandbox
@pytest.mark.parametrize("insist, proven", [(False, True), (True, False)])
async def test_unattended_tasks_say_whether_their_tests_prove_the_change(signs, insist, proven):
    again = ["As intended."] if insist else [write_test(REAL), "Better."]
    first = [call("read_file", path="m.py"), FIX, write_test(LAX)]
    if not insist:
        again[0] = [call("read_file", path="test_m.py"), again[0]]
    executor = AutonomousExecutor(
        root_path=signs, gateway=ScriptedGateway(first, "Done.", *again), model_name=MODEL
    )
    executor.live = False
    assert await executor.execute_autonomous_task("fix sign", approval_mode="Autonomous")
    outcome = executor.last_outcome.to_dict()
    assert outcome["tests_prove_change"] is proven and outcome["validation"] == "passed"


@needs_sandbox
@pytest.mark.parametrize("breaks", [True, False])
async def test_better_tests_that_fail_do_not_cost_the_work(signs, breaks):
    wrong = LAX.replace("== 1", "== 5")
    again = [[call("read_file", path="test_m.py"), write_test(wrong)], "Oops."]
    if not breaks:  # It goes in circles instead.
        again = [call("read_file", path="m.py")] * 5
    first = [call("read_file", path="m.py"), FIX, write_test(LAX)]
    executor = AutonomousExecutor(
        root_path=signs, gateway=ScriptedGateway(first, "Done.", *again), model_name=MODEL
    )
    executor.live = False
    assert await executor.execute_autonomous_task("fix sign", approval_mode="Autonomous")
    outcome = executor.last_outcome
    assert (outcome.text, outcome.tests_prove_change) == ("Done.", False)
    assert (signs / "test_m.py").read_text(encoding="utf-8") == LAX


# The second look -----------------------------------------------------------

CHANGE = [FileChange("m.py", b"a\n", b"b\n")]


@pytest.mark.parametrize(
    "answer, problem",
    [
        ("VERDICT: OK", ""),
        ("**VERDICT: REVISE**\nZero is missing.", "Zero is missing."),
        ("I like it.", ""),
    ],
)
async def test_the_second_look_reads_the_patch_before_the_request(answer, problem):
    asked = []

    async def ask(system, text):
        asked.append(text)
        return "It changes a to b." if len(asked) == 1 else answer

    assert await second_look("handle zero", CHANGE, ask) == problem
    assert "handle zero" not in asked[0] and "+b" in asked[0]
    assert "handle zero" in asked[1] and "It changes a to b." in asked[1]


async def test_a_change_too_long_to_show_is_not_judged(monkeypatch):
    monkeypatch.setattr(checks, "MAX_PATCH_CHARS", 5)
    assert await second_look("x", CHANGE, None) == ""


async def test_its_finding_goes_to_the_model_once(signs):
    agent, gateway, events = make(
        signs,
        *[[call("read_file", path="m.py"), FIX], "Done."],
        *["It handles signs.", "VERDICT: REVISE\nZero is wrong.", "Zero is fine as it is."],
        second_look=True,
    )
    report = await agent.run("fix sign", model=MODEL, mode="auto")
    assert report.text == "Zero is fine as it is." and report.usage.requests == 5
    assert "Zero is wrong." in gateway.requests[-1].messages[-1].content
    assert "Second look: Zero is wrong." in events.notes


async def test_a_failed_second_look_does_not_lose_the_work(signs):
    agent, _gateway, events = make(
        signs,
        *[[call("read_file", path="m.py"), FIX], "Done.", RuntimeError("busy")],
        second_look=True,
    )
    assert (await agent.run("fix sign", model=MODEL, mode="auto")).status == "done"
    assert any("busy" in note for note in events.notes)


# Traces of trying things out -----------------------------------------------


@needs_commands
async def test_files_that_commands_left_behind_are_asked_about_once(signs):
    agent, gateway, _events = make(
        signs,
        [
            call("run_command", command="echo x > trace.json; echo y > wanted.txt; echo >> m.py"),
            call("write_file", path="new.py", content="x = 1"),
        ],
        "Done.",
        call("run_command", command="rm trace.json; echo z > other.txt"),
        "Clean.",
    )
    report = await agent.run("go", model=MODEL, mode="auto")
    told = gateway.requests[2].messages[-1].content
    assert "left new files behind: trace.json, wanted.txt." in told
    assert report.text == "Clean." and len(gateway.requests) == 4
    assert "trace.json" not in report.changed and "wanted.txt" in report.changed


@needs_commands
async def test_commands_that_leave_nothing_cost_no_request(signs):
    trial = call("run_command", command="echo x > trace.json; rm trace.json; echo > asked.txt")
    agent, gateway, _events = make(signs, trial, "Done.")
    await agent.run("Create asked.txt", model=MODEL, mode="auto")
    assert len(gateway.requests) == 2


# What is left out ----------------------------------------------------------


async def test_old_results_are_left_out_in_portions(signs):
    size = LEAVE_OUT_CHARS // 4
    for number in range(20):
        (signs / f"f{number}.txt").write_text(f"{number} " * (size // 3), encoding="utf-8")
    steps = [call("read_file", path=f"f{number}.txt") for number in range(20)]
    agent, gateway, _events = make(signs, *steps, "Done.", window=1_000_000)
    await agent.run("read all", model=MODEL)

    def left_out(request):
        return [
            "left out here" in item.content
            for item in request.messages
            if item.role is MessageRole.TOOL
        ]

    counts = [sum(left_out(request)) for request in gateway.requests]
    assert not any(counts[: RECENT_STEPS + 1]) and counts[-1] >= 4
    assert len(set(counts)) <= 5  # The provider's cache survives most steps.
    last = left_out(gateway.requests[-1])
    assert not any(last[-RECENT_STEPS + 1 :]) and last == sorted(last, reverse=True)
    # The conversation itself stays complete.
    assert all("left out here" not in item.content for item in agent.messages)
    assert "read all" in gateway.requests[-1].messages[0].content


async def test_what_signed_reasoning_was_written_for_stays_as_it_was(signs):
    (signs / "s.txt").write_text(("word " * 50 + "\n") * 100, encoding="utf-8")
    steps = [call("read_file", path="s.txt")] + [
        call("read_file", path="s.txt", start=number) for number in range(2, 17)
    ]
    agent, _gateway, _events = make(signs, *steps, "Done.", window=1_000_000)
    await agent.run("read", model=MODEL)
    before = agent._left_out_before
    assert before
    agent.messages[-1].metadata["native"] = {"provider": "anthropic", "content": []}
    sent = [item.content for item in agent._to_send()]
    agent.messages += agent.messages[1:-1] * 3
    assert [item.content for item in agent._to_send()][: len(sent)] == sent
    assert agent._left_out_before == before


async def test_short_results_stay(signs):
    (signs / "s.txt").write_text("x" * (KEPT_RESULT_CHARS - 100), encoding="utf-8")
    agent, gateway, _events = make(signs, *[call("read_file", path="s.txt")] * 4, "Done.")
    agent._left_out_before = 10_000
    await agent.run("read", model=MODEL)
    assert all("left out" not in text for text in gateway.results())


# Who uses a file -----------------------------------------------------------


def test_users_are_found_by_their_imports(tmp_path):
    files = {
        "pkg/__init__.py": "",
        "pkg/cart.py": "",
        "a.py": "from pkg.cart import total\n",
        "b.py": "import os\nfrom pkg import store, cart\n",
        "c.py": "import pkg.cart as c\n",
        "pkg/d.py": "from .cart import total\n",
        "pkg/e.py": "from . import cart\n",
        "f.py": "from pkg import (\n    store,\n    cart,\n)\n",
        "no3.py": "from pkg import (\n    store,\n)\ncart = 1\n",
        "no1.py": "cart = 1  # from pkg.cart\nfrom other import cart_total\n",
        "no2.py": "from shop import cart\n",
        "web/util.ts": "",
        "web/x.tsx": "import { a } from './util'\n",
        "web/y.js": "const a = require('../web/util.js')\n",
        "web/no.ts": "import { a } from './utilities'\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    names = list(files)
    found = users_of("pkg/cart.py", names, tmp_path)
    assert found == ["a.py", "b.py", "c.py", "pkg/d.py", "pkg/e.py", "f.py"]
    assert users_of("web/util.ts", names, tmp_path) == ["web/x.tsx", "web/y.js"]
    assert users_of("README.md", names, tmp_path) == []


async def test_the_model_hears_once_who_uses_a_changed_file(signs):
    (signs / "app.py").write_text("from m import sign\n", encoding="utf-8")
    back = call("edit_file", path="m.py", old_text="return 1 if", new_text="return +1 if")
    agent, gateway, _events = make(signs, [call("read_file", path="m.py"), FIX, back], "Done.")
    await agent.run("fix", model=MODEL, mode="auto")
    _read, first, second = gateway.results()
    assert "Imported by: app.py" in first and "Imported by" not in second


# Skills --------------------------------------------------------------------


def make_skill(folder, name, description="Does things", body="Step one."):
    (folder / name).mkdir(parents=True)
    text = f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n"
    (folder / name / "SKILL.md").write_text(text, encoding="utf-8")
    return folder / name


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


async def test_skills_are_offered_and_read_when_needed(signs, home):
    skill = make_skill(signs / ".claude" / "skills", "release", "Publish: a version")
    (skill / "steps.md").write_text("Tag it.", encoding="utf-8")
    (skill / ".env").write_text("TOKEN=1", encoding="utf-8")
    (skill / "SKILL.md").write_text(
        "---\nname: release\ndescription: >\n  Publish\n  a version\n---\nRead steps.md --- now.",
        encoding="utf-8",
    )
    calls = [
        call("use_skill", name="release"),
        call("use_skill", name="release", file="steps.md"),
        call("use_skill", name="release", file="../../../m.py"),
        call("use_skill", name="other"),
        call("use_skill", name="release", file=".env"),
    ]
    agent, gateway, _events = make(signs, calls, "Done.")
    await agent.run("release it", model=MODEL)
    assert "- release: Publish a version" in gateway.requests[0].system_prompt
    assert "Read steps.md" not in gateway.requests[0].system_prompt
    body, steps, outside, unknown, secret = gateway.results()
    assert "may hold secrets" in secret
    assert body.startswith("Read steps.md --- now.") and "steps.md" in body.splitlines()
    assert steps == "Tag it."
    assert "outside the skill" in outside and "Known: release" in unknown


async def test_without_skills_there_is_no_tool_for_them(signs, home):
    agent, gateway, _events = make(signs, "Hi.")
    await agent.run("hi", model=MODEL)
    assert "use_skill" not in {spec["name"] for spec in gateway.requests[0].tools}


def test_the_projects_skill_wins_and_broken_ones_are_ignored(signs, home):
    make_skill(config_root() / "skills", "deploy", "Mine")
    make_skill(config_root() / "skills", "notes", "Personal")
    make_skill(signs / ".anka" / "skills", "deploy", "The project's")
    broken = signs / ".anka" / "skills" / "broken"
    broken.mkdir()
    for text in ("no head", "---\nname: x\n---\n", "---\n: [\n---\n", "---\n- a\n---\n"):
        (broken / "SKILL.md").write_text(text, encoding="utf-8")
        found = find_skills(signs)
        assert {name: item.description for name, item in found.items()} == {
            "deploy": "The project's",
            "notes": "Personal",
        }


def test_a_report_that_was_not_run_proves_nothing():
    class Validator:
        async def validate_async(self, _changes):
            return ValidationReport(ValidationStatus.NOT_RUN, "x")

    import asyncio

    assert asyncio.run(checks.tests_need_the_change(Validator(), [])) is None


HALF_NEW = "    if x > 9:\n        return 9\n    return 1 if x > 0 else -1"
HALF = call("edit_file", path="m.py", old_text="    return 1", new_text=HALF_NEW)
MORE = REAL + "    assert sign(10) == 9\n"


@needs_sandbox
@pytest.mark.parametrize("insist", [False, True])
async def test_new_lines_without_a_test_are_sent_back_once(signs, insist):
    more = [call("read_file", path="test_m.py"), write_test(REAL if insist else MORE)]
    agent, gateway, events = make(
        signs, [HALF, write_test(REAL)], "Done.", more, "Better.", validate=True
    )
    told = []
    events.untested = told.append
    await agent.run("fix sign", model=MODEL, mode="auto")
    asked = gateway.requests[2].messages[-1].content
    assert "none of them runs these new lines: m.py:3." in asked
    assert told == (["m.py:3"] if insist else []) and len(gateway.requests) == 4


@needs_sandbox
@pytest.mark.parametrize("wrong", [False, True])
async def test_unattended_tasks_report_new_lines_without_a_test(signs, wrong):
    text = MORE.replace("== 9", "== 8") if wrong else MORE
    more = [call("read_file", path="test_m.py"), write_test(text)]
    first = [call("read_file", path="m.py"), HALF, write_test(REAL)]
    executor = AutonomousExecutor(
        root_path=signs, gateway=ScriptedGateway(first, "Done.", more, "Better."), model_name=MODEL
    )
    executor.live, executor.max_repairs = False, 0
    assert await executor.execute_autonomous_task("fix sign", approval_mode="Autonomous")
    outcome = executor.last_outcome.to_dict()
    # When the better tests fail, the change that passed stays, with what was known about it.
    assert outcome["untested_lines"] == ({"m.py": [3]} if wrong else {})
    assert outcome["tests_prove_change"] is True and outcome["validation"] == "passed"


@needs_sandbox
async def test_a_change_without_tests_is_only_told(signs):
    (signs / "test_m.py").write_text(REAL, encoding="utf-8")
    agent, gateway, events = make(signs, HALF, "Done.", validate=True)
    told = []
    events.untested = told.append
    await agent.run("fix sign", model=MODEL, mode="auto")
    assert told == ["m.py:3"] and len(gateway.requests) == 2


@needs_sandbox
@pytest.mark.parametrize("second", ["fails", "reverts", "deletes"])
async def test_a_finished_change_survives_the_wish_for_more_tests(signs, second):
    first = [call("read_file", path="m.py"), HALF, write_test(REAL)]
    back = [
        call("edit_file", path="m.py", old_text=HALF_NEW, new_text="    return 1"),
        call("delete_file", path="test_m.py"),
    ]
    more = {"fails": [], "reverts": [back, "Back."], "deletes": [back[1:], "Gone."]}[second]
    if second == "deletes":
        (signs / "test_other.py").write_text("def test_other():\n    pass\n", encoding="utf-8")
    gateway = ScriptedGateway(first, "Done.", *more)
    executor = AutonomousExecutor(root_path=signs, gateway=gateway, model_name=MODEL)
    executor.live, executor.max_repairs = False, 0
    done = await executor.execute_autonomous_task("fix sign", approval_mode="Autonomous")
    outcome = executor.last_outcome
    assert done, outcome.error
    assert "x > 9" in (signs / "m.py").read_text(encoding="utf-8")
    assert outcome.tests_prove_change is (None if second == "deletes" else True)


@needs_sandbox
async def test_lines_are_followed_once_for_the_same_change(signs, monkeypatch):
    asked = []
    original = WorkspaceValidator.untested_async

    async def counted(self, *arguments):
        asked.append(1)
        return await original(self, *arguments)

    monkeypatch.setattr(WorkspaceValidator, "untested_async", counted)
    agent, _gateway, _events = make(signs, [HALF, write_test(MORE)], "Done.", "Ok.", validate=True)
    await agent.run("fix sign", model=MODEL, mode="auto")
    assert asked == [1]
