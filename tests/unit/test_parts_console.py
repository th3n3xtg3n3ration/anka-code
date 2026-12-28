# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/parts end to end: two parts in their own copies, a yes, and nothing brought in without tests."""

import asyncio
import contextlib
import json
import os
import subprocess
from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.agent import Agent
from anka.agent import lead as rules
from anka.agent import parts as plans
from anka.agent.policy import Policy, parse_rule
from anka.cli import parts_console
from anka.cli import worktree as worktrees
from anka.execution.checkpoint import CheckpointStore
from anka.gateway import GatewayResponse
from tests.scripted import ScriptedGateway, call


class LeadScripted(ScriptedGateway):
    """The lead's own calls (answers and checks) are answered by the lead rules here, so the
    replies of the scripted parts are not used up by them."""

    async def execute_request(self, request):
        if request.system_prompt == rules.REVIEW_SYSTEM:
            self.requests.append(request)
            return GatewayResponse(text='{"ok": true}', model_name=MODEL_LEAD, cost_usd=0.0)
        if request.system_prompt == rules.LEAD_ANSWER_SYSTEM:
            self.requests.append(request)
            text = '{"answer": "Use what the other part names.", "person": false}'
            return GatewayResponse(text=text, model_name=MODEL_LEAD, cost_usd=0.0)
        return await super().execute_request(request)


MODEL_LEAD = "scripted"

GIT = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@localhost",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@localhost",
}


def git(folder, *args):
    subprocess.run(
        ["git", *args], cwd=folder, check=True, capture_output=True, env={**os.environ, **GIT}
    )


def item(title, file):
    return {"title": title, "task": f"Write {file}.", "files": [file], "needs": []}


def agent_of(root, policy=None):
    """The console's own agent, whose rules the parts work under."""
    return Agent(ScriptedGateway(), root, policy=policy)


class Shell(SimpleNamespace):
    """What the console uses of the shell, and nothing else."""

    def _model_name(self):
        return "scripted"

    def _count(self, _tokens, _cost):
        pass

    def _beside(self, _text):
        return contextlib.nullcontext()

    async def _confirmed(self, shown, no=""):
        self.asked.append(shown)
        return self.says(shown)

    def says(self, _shown):
        return True


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    root = tmp_path / "project"
    root.mkdir()
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "start")
    return root


def shell_for(root, *replies):
    gateway = LeadScripted(*replies)
    console = Console(file=StringIO(), width=120, color_system=None)
    return Shell(
        root_path=root,
        gateway=gateway,
        console=console,
        state=SimpleNamespace(mode="ask"),
        agent=agent_of(root),
        cfg=SimpleNamespace(
            validation=SimpleNamespace(commands=[], timeout_seconds=60.0, max_repairs=0)
        ),
        asked=[],
    ), console


def text_of(request):
    return request.prompt + "\n".join(message.content for message in request.messages)


def part_named(request):
    """The part whose request this is, or '' for the planner's."""
    for name in ("one", "two"):
        if f"Your part: {name}." in text_of(request):
            return name
    return ""


async def test_two_parts_side_by_side_each_in_its_copy_and_nothing_in_the_project(project):
    plan = json.dumps({"parts": [item("one", "one.txt"), item("two", "two.txt")]})
    seen = {}

    def answer(request):
        # Each part writes its file once, then says it is done.
        name = part_named(request)
        count = seen.get(name, 0)
        seen[name] = count + 1
        if not name:
            return "Done."
        if count == 0:
            return call("write_file", path=f"{name}.txt", content=name)
        return f"{name} done."

    shell, console = shell_for(project, plan, answer, answer, answer, answer)
    shell.says = lambda shown: "no test has checked" not in shown
    await parts_console.command(shell, "make two files")
    text = console.file.getvalue()
    assert "no test has checked" in shell.asked[-1]
    assert "1. one: done" in text and "2. two: done" in text, text
    assert "The tests did not run" in text
    assert "one.txt" in text and "two.txt" in text  # Each copy's change is shown.
    assert not (project / "one.txt").exists() and not (project / "two.txt").exists()
    saved = plans.load(project)
    assert [part.state for part in saved.parts] == [plans.DONE, plans.DONE]
    assert all(part.worktree and part.session for part in saved.parts)


async def test_a_passing_result_is_brought_in_after_a_yes_and_undo_can_take_it_back(project):
    (project / "tests").mkdir()
    (project / "tests" / "test_ok.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "tests")
    plan = json.dumps({"parts": [item("one", "one.txt"), item("two", "two.txt")]})
    seen = {}

    def answer(request):
        name = part_named(request)
        seen[name] = seen.get(name, 0) + 1
        if not name:
            return "Done."
        if seen[name] == 1:
            return call("write_file", path=f"{name}.txt", content=name)
        return f"{name} done."

    shell, console = shell_for(project, plan, answer, answer, answer, answer)
    await parts_console.command(shell, "make two files")
    text = console.file.getvalue()
    assert "The tests pass with all of them together" in text, text
    assert (project / "one.txt").read_text(encoding="utf-8").strip() == "one"
    assert (project / "two.txt").read_text(encoding="utf-8").strip() == "two"
    assert "Brought in 2 files" in text
    assert plans.load(project).brought
    # The bring-in is one checkpoint: undoing it takes both files back.
    store = CheckpointStore(project)
    store.undo(store.last_change()["id"])
    assert not (project / "one.txt").exists() and not (project / "two.txt").exists()


async def test_one_part_is_done_as_an_ordinary_request(project):
    plan = json.dumps({"parts": [item("only", "x.txt")]})
    shell, console = shell_for(project, plan)
    done = []

    async def run_agent(text, *_, **__):
        done.append(text)

    shell._run_agent = run_agent
    await parts_console.command(shell, "small thing")
    assert "One part is enough" in console.file.getvalue()
    assert done == ["small thing"]  # What was asked is done all the same.
    assert plans.load(project) is None


async def test_again_without_a_plan_says_so(project):
    shell, _console = shell_for(project)
    with pytest.raises(RuntimeError):
        await parts_console.command(shell, "again")
    assert plans.load(project) is None


async def test_a_failed_part_keeps_its_copy_and_again_does_only_that_part(project):
    plan = json.dumps({"parts": [item("one", "one.txt"), item("two", "two.txt")]})
    seen = {}

    wrote = set()

    def answer(request):
        name = part_named(request)
        seen[name] = seen.get(name, 0) + 1
        if not name:
            return "Done."
        if name == "two" and seen[name] == 1:
            raise RuntimeError("the model is gone")
        if name not in wrote:  # A part that changes nothing is sent back, so each writes once.
            wrote.add(name)
            return call("write_file", path=f"{name}.txt", content=name)
        return f"{name} done."

    shell, console = shell_for(project, plan, answer, answer, answer, answer, answer)
    await parts_console.command(shell, "two things")
    text = console.file.getvalue()
    assert "2. two: failed · scripted. the model is gone" in text, text
    assert "The copies of the failed parts stay" in text
    saved = plans.load(project)
    assert saved.part(1).state == plans.DONE and saved.part(2).state == plans.FAILED
    assert saved.part(2).worktree in [name for name, *_ in worktrees.listing(project)]

    shell.console = Console(file=StringIO(), width=120, color_system=None)
    one_calls, two_calls = seen["one"], seen["two"]
    await parts_console.command(shell, "again")
    again = plans.load(project)
    assert [part.state for part in again.parts] == [plans.DONE, plans.DONE]
    # Part one was not started again; part two was, and its copy was used again.
    assert seen["one"] == one_calls and seen["two"] > two_calls


async def test_parts_naming_the_same_file_run_one_after_the_other(project):
    plan = json.dumps({"parts": [item("one", "shared.txt"), item("two", "shared.txt")]})
    shell, _console = shell_for(project, plan)
    await parts_console.command(shell, "one file twice")
    saved = plans.load(project)
    assert saved.part(2).needs == (1,)


def writer(files, seen, contents=None):
    """Each part writes its file once, then says it is done."""

    def answer(request):
        name = part_named(request)
        seen[name] = seen.get(name, 0) + 1
        if name and seen[name] % 2 == 1:
            text = (contents or {}).get((name, seen[name]), name)
            return call("write_file", path=files[name], content=text)
        return "Done."

    return answer


async def test_a_part_that_changes_what_an_earlier_one_wrote_does_not_conflict_with_it(project):
    first, second = item("one", "shared.txt"), item("two", "shared.txt")
    contents = {("one", 1): "a\nb\n", ("two", 1): "a\nB\nc\n"}
    answer = writer({"one": "shared.txt", "two": "shared.txt"}, {}, contents)
    reads = {"left": 1}

    def reading(request):
        # The tools want a file read before it is written over.
        if part_named(request) == "two" and reads["left"]:
            reads["left"] = 0
            return call("read_file", path="shared.txt")
        return answer(request)

    shell, console = shell_for(
        project, json.dumps({"parts": [first, second]}), *[reading for _ in range(8)]
    )
    await parts_console.command(shell, "one file twice")
    text = console.file.getvalue()
    assert "conflicts" not in text, text
    assert (project / "shared.txt").read_text(encoding="utf-8") == "a\nB\nc\n", text


async def test_a_part_that_conflicts_is_never_left_out_and_is_done_again_from_the_others(project):
    # The model said the parts touch different files, and both wrote the same one.
    plan = json.dumps({"parts": [item("one", "one.txt"), item("two", "two.txt")]})
    seen = {}
    answer = writer({"one": "same.txt", "two": "same.txt"}, seen)
    shell, console = shell_for(project, plan, *[answer for _ in range(4)])
    await parts_console.command(shell, "two things")
    text = console.file.getvalue()
    assert "conflicts in same.txt" in text and "/parts again" in text, text
    assert not (project / "same.txt").exists() and len(shell.asked) == 1
    saved = plans.load(project)
    assert saved.part(2).state == plans.FAILED and saved.part(2).needs == (1,)

    shell.gateway = ScriptedGateway(*[writer({"two": "other.txt"}, {}) for _ in range(1)], "Done.")
    await parts_console.command(shell, "again")
    assert (project / "same.txt").read_text(encoding="utf-8").strip() == "one"
    assert (project / "other.txt").read_text(encoding="utf-8").strip() == "two"
    # The first try of part two is still there.
    assert len([name for name, *_ in worktrees.listing(project) if name.startswith("part2")]) == 2


async def test_a_part_works_under_the_rules_of_the_console(project):
    plan = json.dumps({"parts": [item("one", "one.txt"), item("two", "two.txt")]})
    answer = writer({"one": "one.txt", "two": "two.txt"}, {})
    shell, console = shell_for(project, plan, *[answer for _ in range(6)])
    shell.agent = agent_of(project, Policy([parse_rule("edit:two.txt", "deny", "user")]))
    await parts_console.command(shell, "two things")
    # Part two may not write its file, changes nothing, is sent back, and so the goal is not joined.
    assert not (project / "two.txt").exists() and not (project / "one.txt").exists()
    saved = plans.load(project)
    assert saved.part(1).state == plans.DONE and saved.part(2).state == plans.FAILED
    assert "No file changed" in saved.part(2).last_points


async def test_a_no_at_the_end_can_be_taken_back_with_again(project):
    plan = json.dumps({"parts": [item("one", "one.txt"), item("two", "two.txt")]})
    seen = {}
    answer = writer({"one": "one.txt", "two": "two.txt"}, seen)
    shell, _console = shell_for(project, plan, *[answer for _ in range(4)])
    shell.says = lambda shown: "bringing" not in shown
    await parts_console.command(shell, "two things")
    assert not (project / "one.txt").exists()
    shell.says = lambda _shown: True
    await parts_console.command(shell, "again")
    assert (project / "one.txt").exists() and seen == {"one": 2, "two": 2}


async def test_esc_stops_the_parts_and_again_goes_on(project):
    plan = json.dumps({"parts": [item("one", "one.txt"), item("two", "two.txt")]})
    shell, _console = shell_for(project, plan)
    begun = asyncio.Event()

    async def slow(*_args):
        begun.set()
        await asyncio.sleep(60)

    real, parts_console._work = parts_console._work, slow
    try:
        work = asyncio.ensure_future(parts_console.command(shell, "two things"))
        await asyncio.wait_for(begun.wait(), 20)
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
    finally:
        parts_console._work = real
    saved = plans.load(project)
    assert saved.part(1).state == plans.FAILED and saved.part(1).reason == plans.STOPPED
    assert not any(part.state == plans.WORKING for part in saved.parts)


async def test_two_windows_do_not_work_on_the_same_parts(project, monkeypatch):
    plan = plans.make_plan("x", plans.parse_plan(json.dumps({"parts": [item("one", "a")]})), 1, 1)
    plan.parts[0].state, plan.parts[0].pid = plans.WORKING, os.getppid()
    plans.save(project, plan)
    shell, _console = shell_for(project)
    for words in ("again", "a new goal"):
        with pytest.raises(RuntimeError, match="Another window"):
            await parts_console.command(shell, words)
