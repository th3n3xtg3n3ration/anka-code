# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The page after hours away: what finished, was decided, or waits for the user."""

import asyncio
import json
import sqlite3
import time
from datetime import datetime, timedelta
from io import StringIO

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.agent.specs import FOLDER, REQUIREMENTS, STATE
from anka.cli import away
from anka.cli import shell as shell_module
from anka.cli.ui.composer import TerminalComposer
from anka.conversation.session import ConversationSession, ConversationTurn, SessionManager
from anka.kernel.store import TaskStore
from anka.workspace import config_root

CHOICE = {
    "question": "Empty?",
    "chosen": "Empty values count as not set",
    "other": "they are an error",
    "path": "loader.py",
    "line": 19,
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    return root


def _finish(store, root, description, status, result=None, error=None, ago=60.0):
    task = store.submit(root, description, 2.0)
    store.claim_next(root, "worker-1")
    store.finish(task.id, "worker-1", status, error, result)
    _set(task.id, finished_at=time.time() - ago)
    return task.id


def _set(task_id, **columns):
    db = sqlite3.connect(config_root() / "tasks.db")
    for name, value in columns.items():
        db.execute(f"UPDATE tasks SET {name} = ? WHERE id = ?", (value, task_id))
    db.commit()
    db.close()


def _page(root, since=None, session_id=""):
    found = away.gather(root, since, session_id)
    return found, away.lines(found, since)


def test_hours_days_and_dates_are_read_as_times_on_this_computer():
    now = time.time()
    assert away.parse_since("3h", now) == pytest.approx(now - 3 * 3600)
    assert away.parse_since("2d", now) == pytest.approx(now - 2 * 86400)
    midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    assert away.parse_since("yesterday", now) == pytest.approx(
        (midnight - timedelta(days=1)).timestamp()
    )
    naive = datetime(2026, 12, 25, 9, 0).astimezone()
    assert away.parse_since("2026-12-25 09:00", now) == pytest.approx(naive.timestamp())
    zoned = datetime.fromisoformat("2026-12-25T09:00+03:00").timestamp()
    assert away.parse_since("2026-12-25T09:00+03:00", now) == pytest.approx(zoned)
    with pytest.raises(ValueError):
        away.parse_since("banana")


def test_without_a_queue_the_page_says_so_and_creates_nothing(project):
    found, page = _page(project)
    assert page == ["Nothing finished or waiting for you."]
    assert not (config_root() / "tasks.db").exists()
    assert away.last_visit(project) is None


def test_what_waits_comes_first_and_other_projects_are_left_out(project, tmp_path):
    store = TaskStore()
    other = tmp_path / "other"
    other.mkdir()
    _finish(store, project, "Fix the parser", "failed", {"failure": "tests"}, "Tests still fail")
    _finish(store, project, "Add a flag", "succeeded", {"validation": "passed"})
    _finish(store, other, "Task of another project", "succeeded", {"validation": "passed"})
    _, page = _page(project)
    assert page[1] == "Waits for you:"
    assert page[2] == "  failed: Fix the parser: Tests still fail"
    assert "Finished:" in page
    assert not any("another project" in line for line in page)


def test_proof_says_no_test_ran_unless_the_stored_result_says_one_did(project):
    store = TaskStore()
    _finish(store, project, "Rename a key", "succeeded", {"validation": "not_run", "files": []})
    _finish(
        store,
        project,
        "Add a flag",
        "succeeded",
        {"validation": "passed", "validation_commands": ["pytest -q"], "files": ["a.py"]},
    )
    _, page = _page(project)
    assert "  Rename a key · no test ran · no file changed" in page
    assert "  Add a flag · tests passed: pytest -q · changed: a.py" in page


def test_reasons_are_one_line_and_keep_no_secret(project):
    _finish(
        TaskStore(),
        project,
        "Fix\nthe crash",
        "failed",
        {},
        "boom\napi_key=hunter2222 \x1b[31m",
    )
    _, page = _page(project)
    line = next(item for item in page if "boom" in item)
    assert "hunter2222" not in line and "\x1b" not in line and "\n" not in line
    assert "[redacted]" in line


def test_only_what_ended_after_the_given_time_is_shown(project):
    store = TaskStore()
    _finish(store, project, "Old work", "succeeded", {"validation": "passed"}, ago=7200)
    _finish(store, project, "New work", "succeeded", {"validation": "passed"}, ago=60)
    _, page = _page(project, since=time.time() - 3600)
    assert any("New work" in line for line in page)
    assert not any("Old work" in line for line in page)


def test_a_task_that_waits_for_a_free_limit_says_until_when(project):
    store = TaskStore()
    task = store.submit(project, "Summarize the logs", 2.0)
    back = time.time() + 3600
    _set(task.id, wait_until=back)
    _, page = _page(project)
    assert page[1] == "Waits for you:"
    assert "Summarize the logs" in page[2] and "waits for free requests until" in page[2]


def test_an_interrupted_task_that_runs_again_is_waiting_work(project):
    store = TaskStore()
    task = store.submit(project, "Refactor the store", 2.0)
    _set(task.id, interrupted=1)
    _, page = _page(project)
    assert "  interrupted, runs again: Refactor the store" in page


def test_a_page_never_has_more_than_twenty_five_lines(project):
    store = TaskStore()
    for number in range(40):
        _finish(store, project, f"Task {number}", "succeeded", {"validation": "passed"})
    _, page = _page(project)
    assert len(page) <= away.MAX_LINES
    assert any("more; see anka queue list" in line for line in page)


def test_choices_of_finished_tasks_are_listed_as_decided(project):
    _finish(TaskStore(), project, "Read the config", "succeeded", {"choices": [CHOICE]})
    found, page = _page(project)
    assert page[1] == "Decided without you:"
    assert (
        "Empty values count as not set (other option: they are an error) - loader.py:19" in page[2]
    )
    assert found["decided"][0]["number"] is None


def test_only_the_last_choices_of_the_open_conversation_get_a_number(project):
    folder = config_root() / "sessions"
    manager = SessionManager(folder)
    now = datetime.now().astimezone().isoformat()
    old = ConversationTurn("t1", "first", "answer", choices=[CHOICE])
    old.timestamp = now
    last = ConversationTurn("t2", "second", "answer", choices=[CHOICE, {**CHOICE, "line": 3}])
    last.timestamp = now
    manager.save_session(
        ConversationSession(
            session_id="session-aaaa1111", workspace=str(project), turns=[old, last]
        )
    )
    found, _ = _page(project, session_id="session-aaaa1111")
    numbered = [item for item in found["decided"] if item["number"]]
    assert [item["command"] for item in numbered] == ["/choices 1", "/choices 2"]
    # The choices of an older turn are listed too, but cannot be changed any more.
    assert len(found["decided"]) == 3
    assert [item["number"] for item in found["decided"] if item["command"] == ""] == [None]
    other, _ = _page(project, session_id="session-bbbb2222")
    assert all(item["number"] is None for item in other["decided"])


def test_a_spec_task_that_failed_waits_and_a_finished_one_is_shown(project):
    spec = project / FOLDER / "login"
    spec.mkdir(parents=True)
    (spec / REQUIREMENTS).write_text("# Requirements\n", encoding="utf-8")
    now = time.time()
    state = {
        "tasks": {
            "1": {"failed": True, "failed_at": now - 60},
            "2": {"tests": ["pytest -q"], "files": [], "finished_at": now - 60},
        }
    }
    (spec / STATE).write_text(json.dumps(state), encoding="utf-8")
    found, page = _page(project, since=now - 3600)
    assert any("failed: spec login, task 1" in line for line in page)
    assert any(line.startswith("  spec login, task 2 · tests ran: pytest -q") for line in page)


def test_the_arrival_line_is_only_said_when_something_is_there(project):
    assert away.arrival(project, None) == ""
    _finish(TaskStore(), project, "Done work", "succeeded", {"validation": "passed"})
    line = away.arrival(project, None)
    assert "1 finished" in line and "0 waiting" in line and "/away" in line


def test_the_json_page_holds_the_three_lists_in_full(project):
    _finish(TaskStore(), project, "Done work", "succeeded", {"validation": "passed"})
    found, _ = _page(project)
    data = json.loads(away.as_json(found, None))
    assert set(data) == {"since", "waits", "decided", "finished"}
    assert data["since"] is None and len(data["finished"]) == 1


def test_the_visit_is_noted_and_is_the_default_since(project):
    assert away.visit_since(project) is None
    before = time.time()
    away.note_visit(project)
    assert away.visit_since(project) == pytest.approx(before, abs=5)


def test_without_a_note_the_last_request_is_the_default(project):
    folder = config_root() / "sessions"
    stamp = (datetime.now().astimezone() - timedelta(hours=2)).isoformat()
    turn = ConversationTurn("t1", "hello", "hi", timestamp=stamp)
    session = ConversationSession(session_id="session-cccc3333", workspace=str(project))
    session.turns.append(turn)
    SessionManager(folder).save_session(session)
    assert away.visit_since(project) == pytest.approx(
        datetime.fromisoformat(stamp).timestamp(), abs=1
    )


@pytest.fixture
def console(project, monkeypatch):
    monkeypatch.chdir(project)
    monkeypatch.setattr(
        shell_module,
        "make_console",
        lambda _file: Console(file=StringIO(), width=120, color_system=None),
    )
    original = TerminalComposer.__init__

    def without_terminal(self, *args, **kwargs):
        with create_pipe_input() as pipe:
            original(self, *args, prompt_input=pipe, prompt_output=DummyOutput(), **kwargs)

    monkeypatch.setattr(TerminalComposer, "__init__", without_terminal)
    shell = shell_module.AnkaInteractiveShell()
    shell.model_override = "scripted"

    def run(text):
        shell.console.file.seek(0)
        shell.console.file.truncate()
        asyncio.run(shell.handle(text))
        return shell.console.file.getvalue()

    shell.run = run
    return shell


def test_the_away_command_prints_the_page_and_takes_a_time(console, project):
    _finish(console.store, project, "Done work", "succeeded", {"validation": "passed"})
    assert "Finished:" in console.run("/away")
    assert "Nothing finished or waiting" in console.run("/away 1m")
    with pytest.raises(RuntimeError, match="Use a time"):
        console.run("/away banana")


def test_a_typed_request_notes_the_visit_but_a_command_does_not(console, project):
    async def send(text):
        console._inbox = asyncio.Queue()
        console._submitted(text)

    asyncio.run(send("/away"))
    assert away.last_visit(project) is None
    asyncio.run(send("fix the readme"))
    assert away.last_visit(project) is not None


def test_the_last_request_of_the_conversation_says_what_it_changed(monkeypatch):
    from types import SimpleNamespace

    from anka.execution.validation import ValidationStatus

    monkeypatch.setattr(away, "t", lambda text, **values: text.format(**values))
    passed = SimpleNamespace(
        changed=["cart.py"],
        validation=SimpleNamespace(status=ValidationStatus.PASSED, commands=["pytest -q"]),
    )
    text = away.last_work(passed)
    assert "cart.py" in text and "tests passed: pytest -q" in text
    assert text.startswith("Last in this conversation:")
    not_run = SimpleNamespace(changed=["cart.py"], validation=None)
    assert "no test ran" in away.last_work(not_run)


def test_a_request_that_changed_nothing_says_nothing_about_work():
    from types import SimpleNamespace

    assert away.last_work(None) == ""
    assert away.last_work(SimpleNamespace(changed=[], validation=None)) == ""
