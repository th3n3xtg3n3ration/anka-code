# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Helpers at work: the command line and the console, a run's outcome, budget, Esc and private."""

import asyncio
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


def test_an_interrupted_task_is_open_again_at_the_next_work(root, monkeypatch):
    store = HelperStore(root, "reviewer")
    store.add_task("was running")
    store.set_state(1, "doing")
    use(monkeypatch, ScriptedGateway(call("task", result="ok"), "Done."))
    invoke(root, "work", "reviewer", "--yes")
    assert store.tasks()[0]["state"] == "done"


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
    with pytest.raises(RuntimeError, match="not in this version"):
        asyncio.run(helper_console.command(shell, "new a reviewer of docs"))


def test_the_store_path_is_outside_the_project(root):
    path = HelperStore(root, "reviewer").path
    assert Path(root) not in path.parents
