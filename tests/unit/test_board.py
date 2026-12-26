# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/all and `anka all`: one page over every project of this computer, those that wait first."""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from io import StringIO

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console
from typer.testing import CliRunner

from anka.cli import board
from anka.cli import shell as shell_module
from anka.cli.main import app
from anka.cli.ui.composer import TerminalComposer
from anka.conversation.session import ConversationSession, ConversationTurn, SessionManager
from anka.kernel.store import TaskStore
from anka.screen.live import LIVE_FOLDER
from anka.workspace import config_root


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    return tmp_path


def _projects(home):
    first, second = home / "alpha-app", home / "beta-tool"
    first.mkdir()
    second.mkdir()
    return first, second


def _iso(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat()


def _live(name, **fields):
    folder = config_root() / LIVE_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    now = time.time()
    doc = {
        "pid": fields.pop("pid", None) or os.getpid(),
        "workspace": "",
        "session_id": "",
        "title": "A task",
        "started_at": _iso(now - 120),
        "updated_at": _iso(now),
        "waiting": None,
    }
    doc.update(fields)
    (folder / f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")


def _dead_pid():
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


def _session(session_id, folder, title):
    turn = ConversationTurn("t1", title, "done")
    session = ConversationSession(session_id=session_id, workspace=str(folder), turns=[turn])
    SessionManager(config_root() / "sessions").save_session(session)


def _task(root, description, status, finished_ago=60.0, error=None):
    store = TaskStore()
    task = store.submit(root, description, 2.0)
    if status != "queued":
        store.claim_next(root, "worker-1")
        store.finish(task.id, "worker-1", status, error, {})
        db = sqlite3.connect(config_root() / "tasks.db")
        db.execute(
            "UPDATE tasks SET finished_at = ? WHERE id = ?", (time.time() - finished_ago, task.id)
        )
        db.commit()
        db.close()
    return task.id


def test_nothing_runs_and_nothing_waits_on_an_empty_computer(home):
    assert board.gather() == []
    assert board.lines([]) == ["Nothing runs and nothing waits."]


def test_a_waiting_run_comes_first_then_running_then_what_ended(home):
    first, second = _projects(home)
    _live(
        "waiting",
        workspace=str(first),
        session_id="session-aaaa1111",
        title="Fix the parser",
        waiting={"kind": "approval", "text": "Run the tests?"},
    )
    _live("running", workspace=str(second), session_id="session-bbbb2222", title="Add a flag")
    _session("session-cccc3333", first, "Older talk")
    items = board.gather()
    assert [item.state for item in items] == [board.WAITS, board.RUNS, board.DONE]
    assert items[0].project == "alpha-app"
    text = board.lines(items)
    assert text[0].startswith("● Fix the parser · alpha-app · ")
    assert text[0].endswith("needs your yes: Run the tests?")
    assert text[1].startswith("▸ Add a flag · beta-tool · ")
    assert text[2].startswith("✓ Older talk · alpha-app · ")


def test_a_conversation_that_runs_is_not_listed_again_as_ended(home):
    first, _second = _projects(home)
    _live("running", workspace=str(first), session_id="session-aaaa1111", title="Busy")
    _session("session-aaaa1111", first, "Busy")
    items = board.gather()
    assert [item.state for item in items] == [board.RUNS]


def test_dead_damaged_and_old_runs_are_not_shown(home):
    first, _second = _projects(home)
    _live("dead", pid=_dead_pid(), workspace=str(first), title="Gone")
    _live("old", workspace=str(first), title="Stale", updated_at=_iso(time.time() - 13 * 3600))
    folder = config_root() / LIVE_FOLDER
    (folder / "broken.json").write_text("{not json", encoding="utf-8")
    (folder / "list.json").write_text("[1, 2]", encoding="utf-8")
    assert board.gather() == []


def test_queued_work_of_every_project_and_recent_ends_are_shown(home):
    first, second = _projects(home)
    _task(first, "Queued job", "queued")
    _task(second, "Finished job", "succeeded", finished_ago=60)
    _task(second, "Broken job", "failed", finished_ago=120, error="boom")
    _task(second, "Old job", "succeeded", finished_ago=2 * 86400)
    items = board.gather()
    titles = [item.title for item in items]
    assert "Old job" not in titles
    assert items[0].state == board.RUNS and items[0].what == "queued"
    text = "\n".join(board.lines(items))
    assert "✓ Finished job · beta-tool" in text
    assert "✗ Broken job · beta-tool" in text


def test_titles_have_no_control_characters_and_no_secret(home):
    first, _second = _projects(home)
    _task(first, "Use \x1b[31mred sk-abcdefghijklmnop1234 now", "queued")
    text = "\n".join(board.lines(board.gather()))
    assert "\x1b" not in text
    assert "sk-abcdefghijklmnop1234" not in text


def test_at_most_twenty_lines_and_the_rest_as_a_count(home):
    first, _second = _projects(home)
    for number in range(23):
        _task(first, f"Job {number}", "queued")
    text = board.lines(board.gather())
    assert len(text) == board.MAX_LINES + 1
    assert text[-1] == "… 3 more; see anka all --json"


def test_the_json_page_has_english_names_and_the_way_to_go_on(home):
    first, _second = _projects(home)
    _session("session-dddd4444", first, "Old talk")
    data = json.loads(board.as_json(board.gather()))
    entry = data["items"][0]
    assert entry["state"] == board.DONE
    assert entry["project"] == "alpha-app"
    assert entry["session_id"] == "session-dddd4444"
    assert entry["resume"].endswith("anka, then /resume session-dddd4444")
    assert "when" not in entry


def test_a_project_without_a_task_database_and_a_broken_session_file_still_show(home):
    first, _second = _projects(home)
    folder = config_root() / "sessions"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "session-broken1.json").write_text("{", encoding="utf-8")
    _session("session-good0001", first, "Good talk")
    items = board.gather()
    assert [item.title for item in items] == ["Good talk"]


@pytest.fixture
def console(home, monkeypatch):
    monkeypatch.chdir(home)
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


def test_the_all_command_on_an_empty_computer_says_so(console):
    assert "Nothing runs and nothing waits." in console.run("/all")


def test_enter_on_a_conversation_of_this_project_resumes_it(console, home, monkeypatch):
    _session("session-eeee5555", console.root_path, "Old talk")
    calls = []

    async def pick(title, options):
        calls.append([option.value for option in options])
        return "0"

    monkeypatch.setattr(console.screen, "choose_async", pick)
    resumed = []
    monkeypatch.setattr(console, "_resume", lambda session_id: resumed.append(session_id))
    console.run("/all")
    assert calls == [["0"]]
    assert resumed == ["session-eeee5555"]


def test_a_conversation_of_another_project_is_not_resumed_here(console, home, monkeypatch):
    other = home / "beta-tool"
    other.mkdir()
    _session("session-ffff6666", other, "Their talk")

    async def pick(title, options):
        return "0"

    monkeypatch.setattr(console.screen, "choose_async", pick)
    resumed = []
    monkeypatch.setattr(console, "_resume", lambda session_id: resumed.append(session_id))
    out = console.run("/all")
    assert resumed == []
    assert "belongs to another project" in out


def test_anka_all_prints_the_page_and_json(home):
    first, _second = _projects(home)
    _task(first, "Queued job", "queued")
    runner = CliRunner()
    text = runner.invoke(app, ["all"])
    assert text.exit_code == 0
    assert "▸ Queued job · alpha-app" in text.stdout
    as_json = runner.invoke(app, ["all", "--json"])
    assert as_json.exit_code == 0
    assert json.loads(as_json.stdout)["items"][0]["state"] == board.RUNS


def test_a_live_run_names_its_conversation_so_that_the_page_can_show_it(home):
    from anka.agent.events import AgentEvents
    from anka.screen.live import LiveWatch

    project = home / "alpha-app"
    project.mkdir()
    watch = LiveWatch(AgentEvents(), project)
    watch.session_id = "session-gggg7777"
    watch.begin("Busy task", "Safe", "model")
    try:
        items = board.gather()
        assert [(item.state, item.session_id) for item in items] == [
            (board.RUNS, "session-gggg7777")
        ]
    finally:
        watch.end()
    assert board.gather() == []
