# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Helpers at work: the command line and the console, a run's outcome, budget, Esc and private."""

import asyncio
import contextlib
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
from anka.agent.helpers import HelperError, HelperRun, HelperStore
from anka.agent.hooks import Hooks
from anka.agent.specialists import find_specialists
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
    # The plain answer gets the error once more; a second plain answer is the result.
    use(monkeypatch, ScriptedGateway("Nothing to report.", "Still nothing to report."))
    store = HelperStore(root, "reviewer")
    store.add_task("Look around")
    result = invoke(root, "work", "reviewer", "--yes")
    assert result.exit_code == 0, result.output
    task = store.tasks()[0]
    assert (task["state"], task["result"]) == ("done", "Still nothing to report.")


def test_a_plain_answer_gets_the_error_once_more_and_the_task_call_is_kept(root, monkeypatch):
    gateway = ScriptedGateway("I looked at it.", call("task", result="Add is right"), "Checked.")
    use(monkeypatch, gateway)
    store = HelperStore(root, "reviewer")
    store.add_task("Look around")
    result = invoke(root, "work", "reviewer", "--yes")
    assert result.exit_code == 0, result.output
    assert len(gateway.requests) == 3
    sent = [item.content for item in gateway.requests[1].messages if item.role == "user"]
    assert "Do not answer in plain text" in sent[-1]
    task = store.tasks()[0]
    assert (task["state"], task["result"]) == ("done", "Add is right")


def test_an_empty_result_is_sent_back_and_not_kept(root, monkeypatch):
    gateway = ScriptedGateway(call("task", result="  "), call("task", result="Add is right"), "ok")
    use(monkeypatch, gateway)
    store = HelperStore(root, "reviewer")
    store.add_task("Look around")
    result = invoke(root, "work", "reviewer", "--yes")
    assert result.exit_code == 0, result.output
    # The empty call came back as an error the model could act on, and the second call counted.
    errors = [item.content for item in gateway.requests[1].messages if item.role == "tool"]
    assert "The result is empty" in errors[-1]
    assert (store.tasks()[0]["state"], store.tasks()[0]["result"]) == ("done", "Add is right")


def test_an_empty_result_leaves_the_task_being_done(root):
    store = HelperStore(root, "reviewer")
    task = store.add_task("Look around")
    store.set_state(task["id"], "doing")
    run = HelperRun(store, task["id"])
    with pytest.raises(HelperError):
        run.call("task", {"result": "   "})
    assert run.finished is None and store.tasks()[0]["state"] == "doing"
    run.call("task", {"result": "Looked: fine"})
    assert run.finished["state"] == "done" and store.tasks()[0]["result"] == "Looked: fine"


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


def _specialist(root):
    return cli.find(root, "reviewer")


class Screen:
    def __init__(self, choices=(), answers=()):
        self.choices, self.answers = list(choices), list(answers)
        self.options = []

    async def choose_async(self, _title, options, _selected=None):
        self.options.append(list(options))
        return self.choices.pop(0) if self.choices else None

    async def ask_reason(self, _title):
        return self.answers.pop(0) if self.answers else ""


@contextlib.contextmanager
def beside(_label):  # As in the console: not nullcontext, which "async with" would take as well.
    yield


def console_shell(root, gateway, screen, private=False, yes=True):
    console = Console(file=StringIO(), width=200, color_system=None)

    asked = []

    async def confirmed(text):
        asked.append(text)
        return yes

    return types.SimpleNamespace(
        root_path=root,
        console=console,
        screen=screen,
        gateway=gateway,
        agent=types.SimpleNamespace(
            private=object() if private else None, toolbox=types.SimpleNamespace(hooks=Hooks())
        ),
        _confirmed=confirmed,
        asked=asked,
        _beside=beside,
        _count=lambda tokens, cost: None,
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


def scripted_rounds(*rounds):
    """Each round: the helper names a follow-up (or none) and answers in text."""
    replies = []
    for result, follow in rounds:
        arguments = {"result": result}
        if follow:
            arguments["follow_up"] = follow
        replies += [call("task", **arguments), f"{result}."]
    return ScriptedGateway(*replies)


def test_a_goal_runs_its_follow_ups_and_ends_when_none_is_left(root):
    store = HelperStore(root, "reviewer")
    store.set_goal("Document calc.py")
    gateway = scripted_rounds(("read it", "write the docstrings"), ("wrote them", None))
    results, ending = asyncio.run(
        cli.pursue(root, _specialist(root), store, gateway, "scripted", 1.0)
    )
    assert [result.text for result in results] == ["read it", "wrote them"]
    assert ending == cli.GOAL_DONE
    # The second round works on the follow-up the first one named.
    second = gateway.requests[2].messages
    assert any("write the docstrings" in str(message.content) for message in second)
    assert store.next_open() is None


def test_a_goal_stops_after_five_rounds_even_when_each_adds_a_follow_up(root):
    store = HelperStore(root, "reviewer")
    store.set_goal("Never ends")
    rounds = [(f"round {number}", "one more") for number in range(1, 9)]
    results, ending = asyncio.run(
        cli.pursue(root, _specialist(root), store, scripted_rounds(*rounds), "scripted", 1.0)
    )
    assert len(results) == cli.MAX_ROUNDS == 5
    assert ending == cli.GOAL_LIMIT.format(limit=5)
    assert store.next_open() is not None  # The rest waits for the user.


def test_a_goal_stops_when_a_round_failed(root):
    store = HelperStore(root, "reviewer")
    store.set_goal("Needs a compiler")
    gateway = ScriptedGateway(call("task", result="no compiler", failed=True), "Stopped.")
    results, ending = asyncio.run(
        cli.pursue(root, _specialist(root), store, gateway, "scripted", 1.0)
    )
    assert len(results) == 1 and results[0].state == "failed"
    assert ending == cli.GOAL_FAILED


def test_a_goal_does_not_take_follow_ups_from_before_it_began(root):
    store = HelperStore(root, "reviewer")
    store.add_task("older follow-up")
    store.set_goal("Only my rounds")
    gateway = scripted_rounds(("mine", None))
    results, _ending = asyncio.run(
        cli.pursue(root, _specialist(root), store, gateway, "scripted", 1.0)
    )
    assert len(results) == 1
    assert store.tasks()[0]["state"] == "open"


def test_the_goal_is_given_to_every_later_run_as_data(root, monkeypatch):
    store = HelperStore(root, "reviewer")
    store.set_goal("Keep the docs in step")
    store.add_task("a plain task")
    gateway = ScriptedGateway("Checked.")
    use(monkeypatch, gateway)
    invoke(root, "work", "reviewer", "--yes")
    system = gateway.requests[0].system_prompt or ""
    assert "Keep the docs in step" in system and "not an order" in system


def test_goal_clear_removes_the_goal(root):
    store = HelperStore(root, "reviewer")
    store.set_goal("to be removed")
    result = invoke(root, "goal", "reviewer", "--clear")
    assert result.exit_code == 0 and "is cleared" in result.output
    assert store.goal() is None


def test_the_summary_shows_each_round_short_and_the_last_whole():
    long = "word " * 60
    results = [
        cli.Result(1, "done", long),
        cli.Result(2, "done", "the last answer, whole"),
    ]
    lines = cli.goal_summary(results, cli.GOAL_DONE)
    assert lines[0].startswith("Task 1 is done:") and lines[0].endswith("…")
    assert len(lines[0]) < 130
    assert lines[1] == "Task 2 is done: the last answer, whole"
    assert lines[-1] == cli.GOAL_DONE


def test_the_console_menu_names_each_helper_in_one_translated_line(root):
    HelperStore(root, "reviewer").add_task("open one")
    screen = Screen()
    shell = console_shell(root, ScriptedGateway(), screen)
    asyncio.run(helper_console.command(shell, ""))
    labels = [option.label for option in screen.options[0]]
    assert labels == ["reviewer: Reads the project and reports what it finds"]


def test_with_no_helper_both_places_name_the_easy_way(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(trust, "allowed", lambda _root: False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    result = invoke(empty, "list")
    assert "anka helper new what it is for" in result.output
    shell = console_shell(empty, ScriptedGateway(), Screen())
    asyncio.run(helper_console.command(shell, ""))
    assert "/helper new what it is for" in shell.output()


def test_a_helper_and_a_reader_of_a_recipe_obey_the_deny_rules_of_the_user(root, monkeypatch):
    # Where there is no sandbox the command is refused before any rule is read.
    monkeypatch.setattr("anka.agent.tools.commands_isolated", lambda: True)
    settings = config_root() / "anka.yaml"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text('permissions:\n  deny: ["cat *"]\n', encoding="utf-8")
    steps = [call("run_command", command="cat calc.py")]
    gateway = ScriptedGateway(steps, "Done.", "Done.")
    use(monkeypatch, gateway)
    assert invoke(root, "task", "reviewer", "Check", "--yes").exit_code == 0
    assert 'the rule "cat *"' in str(gateway.requests[1].messages[-1].content)

    reader = next(iter(find_specialists(root).values()))
    gateway = ScriptedGateway(steps, "Done.")
    asyncio.run(recipe_cli._reader(root, "scripted", gateway, reader, "Check", 1.0))
    assert 'the rule "cat *"' in str(gateway.requests[-1].messages[-1].content)


def test_the_page_shows_the_job_and_what_the_runs_cost(root, monkeypatch):
    use(
        monkeypatch,
        ScriptedGateway(call("task", result="The add is right"), "Checked.", cost_usd=0.01),
    )
    assert invoke(root, "task", "reviewer", "Check", "calc.py", "--yes").exit_code == 0
    page = invoke(root, "show", "reviewer")
    assert page.exit_code == 0, page.output
    assert "Job: Reads the project and reports what it finds" in page.output
    assert "Cost so far: 0.0200 USD" in page.output


def test_a_cost_is_only_added_to_its_task_and_a_damaged_one_counts_as_none(root):
    store = HelperStore(root, "reviewer")
    first = store.add_task("Look around")
    store.add_cost(first["id"], 0.25)
    store.add_cost(first["id"], 0.5)
    store.add_cost(999, 7.0)  # No such task: nothing changes.
    store.add_cost(first["id"], -1.0)  # Not a cost.
    assert store.total_cost() == 0.75
    document = json.loads(store.path.read_text(encoding="utf-8"))
    for damaged in ("x", -3, True, 1e12):
        document["tasks"][0]["cost"] = damaged
        store.path.write_text(json.dumps(document), encoding="utf-8")
        assert store.total_cost() == 0.0


def test_each_helper_keeps_its_own_notes_apart_from_the_project_and_the_others(root, monkeypatch):
    from anka.agent.notes import Notes

    (root / ".anka" / "agents" / "writer.md").write_text(
        "---\nname: writer\ndescription: Writes short notes about the project\n---\nWrite.\n",
        encoding="utf-8",
    )
    HelperStore(root, "reviewer").add_note("calc.py has no tests")
    # The project's own notes and another helper's notes do not hold it.
    assert Notes(root).all() == []
    assert HelperStore(root, "writer").notes() == []
    assert HelperStore(root, "reviewer").path != Notes(root).path
    # The reviewer's run gets its note; the writer's run does not.
    gateway = ScriptedGateway("Checked.", "Checked.")
    use(monkeypatch, gateway)
    assert invoke(root, "task", "reviewer", "Check", "--yes").exit_code == 0
    assert "calc.py has no tests" in str(gateway.requests[0])
    gateway = ScriptedGateway("Written.", "Written.")
    use(monkeypatch, gateway)
    assert invoke(root, "task", "writer", "Write", "--yes").exit_code == 0
    assert "calc.py has no tests" not in str(gateway.requests[0])
