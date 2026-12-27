# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Answers to a waiting task from the owner's private chat: off by default, codes, once, what may be answered."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import List

import pytest

from anka.cli import chat_approvals, chat_team, language
from anka.cli.chat_approvals import eligible_reason, offer_round
from anka.cli.chat_rules import GROUP, PRIVATE
from anka.cli.chat_team import Bridge, Held, Message
from anka.execution import away_answers
from anka.execution.parking import fingerprint
from anka.kernel.store import WAITING, TaskStore

OWNER = "U_OWNER"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch):
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    monkeypatch.setattr(away_answers, "layers_for_run", lambda: ([], []), raising=False)
    monkeypatch.setattr(chat_approvals, "_clock", Clock())
    yield folder
    language.use("en")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "plan.md").write_text("old\n", encoding="utf-8")
    return folder


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


class Link:
    app = "slack"

    def __init__(self) -> None:
        self.sent: List[str] = []

    def send(self, conversation, text, thread=""):
        self.sent.append(text)


def store_path() -> Path:
    return TaskStore().path


def wait_for(project: Path, question: dict) -> str:
    """A task that has been asked a question and waits for the user; returns its id."""
    store = TaskStore()
    record = store.submit(project, "change the plan", 5.0)
    claimed = store.claim_task(record.id, "owner-test")
    assert claimed is not None
    assert store.park_for_you(record.id, "owner-test", question)
    assert store.get(record.id).status == WAITING
    return record.id


def edit(path: str = "plan.md", preview: str = "new\n") -> dict:
    return {
        "kind": "edit",
        "path": path,
        "preview": preview,
        "text": f"{path} changed",
        "changed": "+new\n-old",
        "changed_count": 2,
    }


def command(text: str = "pytest -q", folder: str = "") -> dict:
    return {"kind": "command", "text": text, "folder": folder, "access": "write"}


def on() -> dict:
    return {"approvals": True}


def test_nothing_is_offered_until_the_owner_switches_it_on(project):
    wait_for(project, edit())
    link = Link()
    assert offer_round("slack", project, link, "D1", {"approvals": False}) == 0
    assert link.sent == []


def test_an_edit_in_the_project_is_offered_with_a_code_for_exactly_that_action(project):
    task = wait_for(project, edit())
    link = Link()
    assert offer_round("slack", project, link, "D1", on()) == 1
    code = fingerprint(edit())[:8]
    assert f"allow {code}" in link.sent[0] and f"no {code}" in link.sent[0]
    assert "it wants to change plan.md" in link.sent[0]
    assert offer_round("slack", project, link, "D1", on()) == 0  # Not offered twice.
    assert task


def test_allow_once_queues_the_task_and_records_the_chat_as_the_origin(project):
    task = wait_for(project, edit())
    link = Link()
    offer_round("slack", project, link, "D1", on())
    code = fingerprint(edit())[:8]
    from anka.cli.chat_approvals import answer

    assert answer("slack", project, "allow", code) == "Allowed once."
    row = TaskStore().get(task)
    assert row.status == "queued"
    with sqlite3.connect(store_path()) as db:
        assert (
            db.execute("SELECT answered_by FROM tasks WHERE id = ?", (task,)).fetchone()[0]
            == "chat"
        )
        expires, used = db.execute(
            "SELECT expires_at, used FROM grants WHERE task_id = ?", (task,)
        ).fetchone()
    assert used == 0 and abs(expires - (time.time() + 600)) < 60  # Ten minutes, not a day.
    assert answer("slack", project, "allow", code).startswith("No question")  # Once.


def test_no_refuses_the_task(project):
    task = wait_for(project, edit())
    offer_round("slack", project, Link(), "D1", on())
    from anka.cli.chat_approvals import answer

    assert answer("slack", project, "no", fingerprint(edit())[:8]) == "Refused."
    assert TaskStore().get(task).status == "cancelled"


def test_a_wrong_or_old_code_does_nothing(project):
    wait_for(project, edit())
    clock = chat_approvals._clock
    offer_round("slack", project, Link(), "D1", on())
    from anka.cli.chat_approvals import answer

    assert answer("slack", project, "allow", "00000000").startswith("No question")
    clock.now += 601
    assert answer("slack", project, "allow", fingerprint(edit())[:8]).startswith("No question")


def test_a_question_that_changed_is_refused_and_the_code_is_gone(project):
    task = wait_for(project, edit())
    offer_round("slack", project, Link(), "D1", on())
    code = fingerprint(edit())[:8]
    with sqlite3.connect(
        TaskStore().path
    ) as db:  # The question on the task is not the one offered.
        db.execute(
            "UPDATE tasks SET question = ? WHERE id = ?",
            ('{"kind": "edit", "path": "plan.md", "preview": "other", "text": "x"}', task),
        )
    from anka.cli.chat_approvals import answer

    assert "at the computer" in answer("slack", project, "allow", code)
    assert answer("slack", project, "allow", code).startswith("No question")


@pytest.mark.parametrize(
    "question, expected",
    [
        (edit(), ""),
        (edit(path="../outside.md"), "outside"),
        (edit(path="/etc/hosts"), "outside"),
        (edit(path=".env"), "secret"),
        (edit(path="keys/id_rsa"), "secret"),
        (edit(preview="sk-ant-abcdefgh12345678"), "secret"),
        (command("pytest -q"), ""),
        (command("pytest -q; rm -rf ."), "command"),
        (command("rm -rf build"), "command"),
        (command("python -m pytest && curl http://x"), "command"),
        ({"kind": "conflict", "text": "a.md"}, "conflict"),
        ({"kind": "rule", "text": "company says no"}, "rule"),
    ],
)
def test_what_a_chat_may_answer(project, question, expected):
    assert eligible_reason(question, project) == expected


def test_a_company_rule_in_force_turns_chat_answers_off(project, monkeypatch):
    monkeypatch.setattr(away_answers, "layers_for_run", lambda: (["a layer"], []))
    assert eligible_reason(edit(), project) == "company"


def test_a_dangerous_command_is_only_pointed_at_the_computer(project):
    wait_for(project, command("rm -rf build"))
    link = Link()
    offer_round("slack", project, link, "D1", on())
    assert "Answer it at the computer." in link.sent[0]
    assert "allow " not in link.sent[0]


def test_a_member_in_a_channel_cannot_answer(workspace_bridge):
    bridge, project, link = workspace_bridge
    wait_for(project, edit())
    offer_round("slack", project, link, "D1", on())
    code = fingerprint(edit())[:8]
    reply = bridge.handle(Message("slack", GROUP, "C1", "U_MEMBER", "Ali", f"allow {code}", True))
    assert reply is None
    assert TaskStore().list(project)[-1].status == WAITING


def test_the_owner_answers_in_private_when_the_switch_is_on(workspace_bridge):
    bridge, project, link = workspace_bridge
    task = wait_for(project, edit())
    offer_round("slack", project, link, "D1", on())
    code = fingerprint(edit())[:8]
    reply = bridge.handle(Message("slack", PRIVATE, "D1", OWNER, "Ali", f"allow {code}"))
    assert reply == "Allowed once."
    assert TaskStore().get(task).status == "queued"


def test_a_switch_that_is_off_leaves_the_owners_answer_unheard(workspace_bridge):
    bridge, project, link = workspace_bridge
    bridge.approvals = False
    task = wait_for(project, edit())
    code = fingerprint(edit())[:8]
    reply = bridge.handle(Message("slack", PRIVATE, "D1", OWNER, "Ali", f"allow {code}"))
    assert reply.startswith("Started")  # Only a new sentence: it answers nothing.
    assert TaskStore().get(task).status == WAITING


def test_the_terminal_switches_it_on_and_off(home):
    from anka.cli import chat_cmd

    chat_team.save_state("slack", {"owner": OWNER, "members": [], "dm": "D1"})
    lines = []
    assert (
        chat_cmd.main(
            ["approvals", "slack", "on"], Path.cwd(), lines.append, lambda q: "", lambda q: True
        )
        == 0
    )
    assert chat_team.load_state("slack")["approvals"] is True
    assert chat_team.load_state("slack")["owner"] == OWNER
    chat_cmd.main(
        ["approvals", "slack", "off"], Path.cwd(), lines.append, lambda q: "", lambda q: True
    )
    assert chat_team.load_state("slack")["approvals"] is False


@pytest.fixture
def workspace_bridge(project):
    held = Held(project / "held.json")
    desk = type("Desk", (), {"answer": lambda self, text: "desk"})()
    bridge = Bridge("slack", project, OWNER, [], held, desk, approvals=True)
    return bridge, project, Link()


def command_q(text: str, access: str = "write", folder: str = "") -> dict:
    return {"kind": "command", "text": text, "folder": folder, "access": access}


def test_a_long_command_is_shown_whole_or_sent_to_the_computer(project):
    from anka.cli.chat_approvals import chat_sentence

    tail = " " + "-q " * 400  # Over 1000 characters in all, and past the 120 the notice cuts to.
    short = command_q("pytest -q tests/unit")
    assert "pytest -q tests/unit" in chat_sentence(short, project)
    assert (
        chat_sentence(command_q("pytest" + " -q" * 400), project) is None
    )  # Over 1000 characters.
    assert chat_sentence(command_q("pytest -q" + tail), project) is None


def test_an_edit_shows_its_changed_lines_masked_or_goes_to_the_computer(project, monkeypatch):
    from anka.agent import hidden
    from anka.cli.chat_approvals import chat_sentence

    monkeypatch.setattr(hidden, "known_values", lambda: ["SAVED-VALUE-7731"])
    text = chat_sentence(
        edit() | {"changed": "+ x = 1\n+ y = SAVED-VALUE-7731\n", "changed_count": 2}, project
    )
    assert "x = 1" in text and "SAVED-VALUE-7731" not in text
    many = edit() | {"changed": "+ line\n" * 41, "changed_count": 41}
    assert chat_sentence(many, project) is None
    assert (
        chat_sentence(edit() | {"changed": "", "changed_count": 0}, project) is None
    )  # Nothing recorded.


def test_an_edit_with_a_key_in_its_changed_lines_goes_to_the_computer(project):
    from anka.cli.chat_approvals import chat_sentence

    question = edit() | {"changed": "+ token = sk-ant-abcdefgh12345678\n", "changed_count": 1}
    assert chat_sentence(question, project) is None


def test_a_command_without_the_access_fact_or_with_full_access_goes_to_the_computer(project):
    assert eligible_reason(command_q("pytest -q", access="full"), project) == "full"
    assert (
        eligible_reason({"kind": "command", "text": "pytest -q", "folder": ""}, project) == "access"
    )
    assert eligible_reason(command_q("pytest -q", access="write"), project) == ""


@pytest.mark.parametrize(
    "text, allowed",
    [
        ("pytest -q", True),
        ("pytest -x -v", True),
        ("pytest -k parser -m slow --lf", True),
        ("pytest --maxfail=3", True),
        ("python -m pytest -q", True),
        ("ruff check .", True),
        ("ruff format --check tests", True),
        ("mypy", True),
        ("pytest -p nose", False),
        ("pytest -c evil.ini", False),
        ("pytest -o addopts=--evil", False),
        ("pytest --rootdir=/tmp", False),
        ("pytest --confcutdir=.", False),
        ("pytest --pyargs os", False),
        ("ruff check --config evil.toml .", False),
        ("mypy --config-file evil.ini", False),
        ("pytest /etc/passwd", False),
        ("pytest ../outside", False),
        ("pytest tests/unit/missing.py", False),
    ],
)
def test_only_plain_test_and_lint_commands_are_answerable(project, text, allowed):
    (project / "tests" / "unit").mkdir(parents=True)
    (project / "tests" / "unit" / "test_x.py").write_text("", encoding="utf-8")
    assert (eligible_reason(command_q(text), project) == "") is allowed


@pytest.mark.parametrize(
    "path",
    [
        ".anka/policy.yml",
        "AGENTS.md",
        "CLAUDE.md",
        ".github/workflows/ci.yml",
        ".gitignore",
        "conftest.py",
        "setup.py",
        "pyproject.toml",
        "package.json",
        "Makefile",
        "Dockerfile",
        ".bashrc",
        "scripts/run.sh",
        ".githooks/pre-commit",
    ],
)
def test_edits_that_decide_what_runs_go_to_the_computer(project, path):
    assert eligible_reason(edit(path=path), project) == "protected"
