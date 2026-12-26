# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Helpers at work: the command line and the console, a run's outcome, budget, Esc and private."""

import asyncio
import json
import os
import subprocess
import sys
import types
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from anka.agent import trust
from anka.agent.helpers import HelperStore, instructions_with_notes, notes_for_run
from anka.cli import helper as cli
from anka.cli import helper_console
from anka.cli import recipe as recipe_cli
from anka.cli.main import app
from anka.workspace import config_root
from tests.scripted import ScriptedGateway, call

AGENT = (
    "---\nname: reviewer\ndescription: Reads the project and reports what it finds\n---\n"
    "You read the code and say what is wrong. You change nothing.\n"
)


@pytest.fixture(autouse=True)
def trusted(monkeypatch):
    monkeypatch.setattr(trust, "allowed", lambda _root: True)


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "project"
    (folder / ".anka" / "agents").mkdir(parents=True)
    (folder / ".anka" / "agents" / "reviewer.md").write_text(AGENT, encoding="utf-8")
    (folder / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    return folder


def use(monkeypatch, gateway):
    monkeypatch.setattr(recipe_cli, "make_gateway", lambda: gateway)


def invoke(root, *args):
    return CliRunner().invoke(app, ["helper", *args, "--root", str(root)], env={"COLUMNS": "300"})


def test_the_list_says_when_there_are_no_helpers(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    result = invoke(empty, "list")
    assert result.exit_code == 0 and "No helpers yet" in result.output


def test_a_task_given_later_is_only_kept(root):
    result = invoke(root, "task", "reviewer", "Check", "calc.py", "--later")
    assert result.exit_code == 0 and "Task 1 is open" in result.output
    page = invoke(root, "show", "reviewer")
    assert "[open] Check calc.py" in page.output
    assert "Last results" in page.output


def test_a_task_is_not_run_without_a_yes_in_a_pipe(root):
    result = invoke(root, "task", "reviewer", "Check", "calc.py")
    assert result.exit_code == 1
    assert "Nothing runs without a yes" in result.output
    assert HelperStore(root, "reviewer").tasks() == []  # Refused before anything is kept.


def test_a_task_runs_once_with_yes_and_its_result_is_kept(root, monkeypatch):
    gateway = ScriptedGateway([call("task", result="The add function is right")], "Checked.")
    use(monkeypatch, gateway)
    result = invoke(root, "task", "reviewer", "Check", "calc.py", "--yes")
    assert result.exit_code == 0, result.output
    assert "Task 1 is done: The add function is right" in result.output
    task = HelperStore(root, "reviewer").tasks()[0]
    assert (task["state"], task["result"]) == ("done", "The add function is right")


def test_a_run_without_a_task_call_counts_as_done_with_its_answer(root, monkeypatch):
    use(monkeypatch, ScriptedGateway("Nothing to report."))
    store = HelperStore(root, "reviewer")
    store.add_task("Look around")
    result = invoke(root, "work", "reviewer", "--yes")
    assert result.exit_code == 0, result.output
    task = store.tasks()[0]
    assert (task["state"], task["result"]) == ("done", "Nothing to report.")


def test_the_helper_keeps_a_note_that_the_next_run_gets_as_data(root, monkeypatch):
    gateway = ScriptedGateway(
        [call("note", text="calc.py has add only"), call("task", result="ok")], "Done."
    )
    use(monkeypatch, gateway)
    store = HelperStore(root, "reviewer")
    store.add_task("Check")
    invoke(root, "work", "reviewer", "--yes")
    assert store.notes() == ["calc.py has add only"]
    # The next run starts with the note as data, marked as possibly out of date.
    gateway2 = ScriptedGateway("ok")
    use(monkeypatch, gateway2)
    store.add_task("Check again")
    invoke(root, "work", "reviewer", "--yes")
    system = gateway2.requests[0].system_prompt or ""
    assert "calc.py has add only" in system and "may be out of date" in system


def test_a_task_with_no_budget_left_is_not_started(root, monkeypatch):
    store = HelperStore(root, "reviewer")
    store.add_task("First")
    store.add_task("Second")
    results = asyncio.run(
        cli.work_open(root, _specialist(root), store, ScriptedGateway(), "scripted", 0.0)
    )
    assert results[0].state == "open" and "budget is used up" in results[0].text
    assert [task["state"] for task in store.tasks()] == ["open", "open"]


def test_a_stop_by_esc_leaves_the_task_open(root):
    store = HelperStore(root, "reviewer")
    task = store.add_task("Long one")

    def stop(_request):
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            cli.run_task(
                root, _specialist(root), store, ScriptedGateway(stop), "scripted", 1.0, task
            )
        )
    assert store.tasks()[0]["state"] == "open"


def _owned_by(store, number, pid):
    """Put a task in progress as if process pid were doing it, and save the file."""
    document = json.loads(store.path.read_text(encoding="utf-8"))
    for task in document["tasks"]:
        if task["id"] == number:
            task.update(state="doing", owner=pid)
    store.path.write_text(json.dumps(document), encoding="utf-8")


def ended_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def test_an_interrupted_task_is_open_again_at_the_next_work(root, monkeypatch):
    store = HelperStore(root, "reviewer")
    store.add_task("was running")
    _owned_by(store, 1, ended_pid())
    use(monkeypatch, ScriptedGateway(call("task", result="ok"), "Done."))
    invoke(root, "work", "reviewer", "--yes")
    assert store.tasks()[0]["state"] == "done"


def test_a_task_another_running_process_does_stays_as_it_is(root):
    store = HelperStore(root, "reviewer")
    store.add_task("in another window")
    _owned_by(store, 1, os.getpid())
    assert store.recover() == 0
    assert store.tasks()[0]["state"] == "doing"


def test_a_goal_stops_when_its_command_passes(root, monkeypatch):
    store = HelperStore(root, "reviewer")
    store.set_goal("add works", "make check")
    gateway = ScriptedGateway(call("task", result="looked"), "Looked.")
    stub_command(monkeypatch, met=True)
    answer = asyncio.run(
        cli.pursue(root, _specialist(root), store, gateway, "scripted", 1.0, rounds=3)
    )
    assert answer == cli.GOAL_MET


def test_a_goal_stops_when_the_helper_says_why_not(root, monkeypatch):
    stub_command(monkeypatch, met=False)
    store = HelperStore(root, "reviewer")
    store.set_goal("add works", "make check")
    gateway = ScriptedGateway(call("task", result="no compiler here", failed=True), "Stopped.")
    answer = asyncio.run(
        cli.pursue(root, _specialist(root), store, gateway, "scripted", 1.0, rounds=3)
    )
    assert "no compiler here" in answer
    assert len(gateway.requests) == 2  # The tool call, then the answer: one round only.


def test_a_goal_has_a_round_limit(root, monkeypatch):
    stub_command(monkeypatch, met=False)
    store = HelperStore(root, "reviewer")
    store.set_goal("never", "make check")
    gateway = ScriptedGateway(
        *[reply for _ in range(2) for reply in (call("task", result="tried"), "Tried.")]
    )
    answer = asyncio.run(
        cli.pursue(root, _specialist(root), store, gateway, "scripted", 1.0, rounds=2)
    )
    assert answer == cli.GOAL_LIMIT.format(limit=2)


def test_forgetting_a_note_from_the_command_line(root):
    store = HelperStore(root, "reviewer")
    store.add_note("The tests are in tests/unit")
    result = invoke(root, "forget", "reviewer", "the tests are")
    assert result.exit_code == 0 and "Struck" in result.output
    assert store.notes() == []


def test_clear_asks_before_it_removes_anything(root):
    store = HelperStore(root, "reviewer")
    store.add_note("kept")
    result = invoke(root, "clear", "reviewer")
    assert result.exit_code == 1 and store.notes() == ["kept"]
    result = invoke(root, "clear", "reviewer", "--yes")
    assert result.exit_code == 0 and store.notes() == []


def test_an_unknown_helper_is_said_so(root):
    result = invoke(root, "show", "nobody")
    assert result.exit_code == 1 and "There is no helper named nobody" in result.output


def test_ask_agent_gets_the_notes_as_data_and_never_the_secrets(root):
    store = HelperStore(root, "reviewer")
    store.add_note("calc.py has add only")
    text = instructions_with_notes("Read.", notes_for_run(root, "reviewer"))
    assert text.startswith("Read.") and "calc.py has add only" in text
    assert notes_for_run(root, "other") == []


def stub_command(monkeypatch, met):
    """A goal's command is not run here: the test says whether it passes."""

    class Checked:
        def __init__(self, _root):
            pass

        async def condition_async(self, _command, _changes):
            return types.SimpleNamespace(met=met, reason="", output="")

    monkeypatch.setattr(cli, "WorkspaceValidator", Checked)


def _specialist(root):
    return cli.find(root, "reviewer")


class Screen:
    def __init__(self, choices=(), answers=()):
        self.choices, self.answers = list(choices), list(answers)

    async def choose_async(self, _title, _options, _selected=None):
        return self.choices.pop(0) if self.choices else None

    async def ask_reason(self, _title):
        return self.answers.pop(0) if self.answers else ""


def console_shell(root, gateway, screen, private=False, yes=True):
    console = Console(file=StringIO(), width=200, color_system=None)

    async def confirmed(_text):
        return yes

    return types.SimpleNamespace(
        root_path=root,
        console=console,
        screen=screen,
        gateway=gateway,
        agent=types.SimpleNamespace(private=object() if private else None),
        _confirmed=confirmed,
        _model_name=lambda: "scripted",
        output=lambda: console.file.getvalue(),
    )


def test_the_console_refuses_in_a_private_conversation(root):
    shell = console_shell(root, ScriptedGateway(), Screen(), private=True)
    with pytest.raises(RuntimeError, match="private conversation"):
        asyncio.run(helper_console.command(shell, "reviewer Check calc.py"))
    assert HelperStore(root, "reviewer").tasks() == []


def test_the_console_gives_a_task_and_runs_it_after_a_yes(root):
    gateway = ScriptedGateway([call("task", result="all fine")], "Checked.")
    shell = console_shell(root, gateway, Screen())
    asyncio.run(helper_console.command(shell, "reviewer Check calc.py"))
    assert "Task 1 is done: all fine" in shell.output()


def test_the_console_adds_a_later_task_without_running(root):
    gateway = ScriptedGateway()
    shell = console_shell(root, gateway, Screen())
    asyncio.run(helper_console.command(shell, "reviewer later Look at docs"))
    assert gateway.requests == []
    assert HelperStore(root, "reviewer").next_open()["text"] == "Look at docs"


def test_the_console_nothing_runs_without_a_yes(root):
    gateway = ScriptedGateway()
    shell = console_shell(root, gateway, Screen(), yes=False)
    asyncio.run(helper_console.command(shell, "reviewer Check calc.py"))
    assert gateway.requests == []
    assert HelperStore(root, "reviewer").tasks() == []


def test_the_console_page_menu_can_forget_a_note(root):
    store = HelperStore(root, "reviewer")
    store.add_note("an old note")
    screen = Screen(choices=["forget"], answers=["an old"])
    shell = console_shell(root, ScriptedGateway(), screen)
    asyncio.run(helper_console.command(shell, "reviewer"))
    assert store.notes() == []
    assert "Struck" in shell.output()


def test_the_console_unknown_helper_and_new_are_refused(root):
    shell = console_shell(root, ScriptedGateway(), Screen())
    with pytest.raises(RuntimeError, match="no helper named nobody"):
        asyncio.run(helper_console.command(shell, "nobody"))
    with pytest.raises(RuntimeError, match="Say what the helper is for"):
        asyncio.run(helper_console.command(shell, "new"))


def test_the_store_path_is_outside_the_project(root):
    path = HelperStore(root, "reviewer").path
    assert Path(root) not in path.parents


NEW_AGENT = (
    "---\nname: docs-check\ndescription: Checks that the docs match the code\n---\n"
    "Read the docs and the code and list the differences. You change nothing.\n"
)


def test_a_helper_from_words_gets_one_more_try_then_the_users_own_words(root):
    gateway = ScriptedGateway("not a helper file", NEW_AGENT)
    name, text = asyncio.run(cli.write_helper(_ask(gateway), "check the docs"))
    assert name == "docs-check" and "name: docs-check" in text
    assert "problem" in gateway.requests[1].prompt  # The second try names the problem.


def test_a_broken_head_is_replaced_by_the_users_own_words():
    gateway = ScriptedGateway("no head at all", "---\nname: docs\nReads the docs.")
    name, text = asyncio.run(cli.write_helper(_ask(gateway), "check: the docs"))
    assert name == "check-the-docs"
    assert 'description: "check: the docs"' in text
    assert text.split("---\n")[-1].strip() == "Reads the docs."


def _ask(gateway):
    async def ask(system, text):
        reply = await gateway.execute_request(
            types.SimpleNamespace(system_prompt=system, prompt=text)
        )
        return reply.text, 0.0

    return ask


def test_new_writes_the_file_into_the_own_folder_after_a_yes(monkeypatch):
    use(monkeypatch, ScriptedGateway(NEW_AGENT))
    result = CliRunner().invoke(app, ["helper", "new", "check", "docs", "--yes"])
    assert result.exit_code == 0, result.output
    assert (config_root() / "agents" / "docs-check.md").read_text(encoding="utf-8") == NEW_AGENT


def test_new_without_a_yes_saves_nothing_in_a_pipe(monkeypatch):
    use(monkeypatch, ScriptedGateway(NEW_AGENT))
    result = CliRunner().invoke(app, ["helper", "new", "check", "docs"])
    assert result.exit_code == 1 and "Nothing runs without a yes" in result.output
    assert not (config_root() / "agents" / "docs-check.md").exists()


def test_a_new_helper_never_replaces_a_file(monkeypatch, root):
    first = cli.save_new("docs-check", NEW_AGENT)
    second = cli.save_new("docs-check", NEW_AGENT.replace("differences", "gaps"))
    assert first.name == "docs-check.md" and second.name == "docs-check-2.md"
    assert "gaps" not in first.read_text(encoding="utf-8")
    assert cli.find(root, "docs-check-2").name == "docs-check-2"


def test_the_console_new_saves_only_after_a_yes(root):
    shell = console_shell(root, ScriptedGateway(NEW_AGENT), Screen(), yes=True)
    asyncio.run(helper_console.command(shell, "new check the docs"))
    assert (config_root() / "agents" / "docs-check.md").exists()
    assert "Saved" in shell.output()
    shell = console_shell(
        root, ScriptedGateway(NEW_AGENT.replace("docs-check", "other")), Screen(), yes=False
    )
    asyncio.run(helper_console.command(shell, "new check the docs"))
    assert not (config_root() / "agents" / "other.md").exists()
    assert "Nothing was saved." in shell.output()


def test_the_goal_command_line_stops_when_the_command_passes(root, monkeypatch):
    stub_command(monkeypatch, met=True)
    use(monkeypatch, ScriptedGateway(call("task", result="looked"), "Looked."))
    result = invoke(root, "goal", "reviewer", "add", "works", "--command", "make check", "--yes")
    assert result.exit_code == 0, result.output
    assert "The goal is met" in result.output
    assert HelperStore(root, "reviewer").goal() == {"text": "add works", "command": "make check"}


def test_follow_ups_wait_for_the_user_even_when_every_run_adds_one(root, monkeypatch):
    store = HelperStore(root, "reviewer")
    store.add_task("first")
    store.add_task("second")

    async def always_follow_up(_root, _specialist, store, _gateway, _model, _budget, task):
        store.set_state(task["id"], "done", "ok")
        store.add_task("one more, always")
        return cli.Result(task["id"], "done", "ok")

    monkeypatch.setattr(cli, "run_task", always_follow_up)
    results = asyncio.run(cli.work_open(root, _specialist(root), store, None, "m", 1.0))
    assert [result.number for result in results] == [1, 2]
    open_now = [task for task in store.tasks() if task["state"] == "open"]
    assert len(open_now) == 2 and all(task["text"] == "one more, always" for task in open_now)
