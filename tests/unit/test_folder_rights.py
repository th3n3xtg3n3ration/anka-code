# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Always in this folder: the user lets Anka change the files directly in one folder without a
question each time. It never covers a deletion, a file that a rule asks about, or a file with a
warning, and it never reaches another folder.

Who could abuse it: a model (it only proposes; the answer is the user's), a project's file (a rule
of the project asks each time and cannot be turned off by a folder), a file name that tries to
climb out of the project, and a file with a warning from the package check.
"""

from types import SimpleNamespace

import pytest

from anka.agent import packages
from anka.agent.events import AgentEvents, Approval, Decision
from anka.agent.permissions import Permissions
from anka.agent.policy import Policy, Rule
from anka.agent.tools import Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore


class Answers(AgentEvents):
    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    async def approve(self, request):
        self.asked.append(request)
        return self.answers.pop(0) if self.answers else Decision(False, reason="no answer")


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    root = tmp_path / "shop"
    (root / "src").mkdir(parents=True)
    (root / "lib").mkdir()
    (root / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    (root / "src" / "b.py").write_text("y = 2\n", encoding="utf-8")
    return root


def turn_for(root):
    return TurnContext("ask", CheckpointStore(root, root.parent / "state").begin("t"))


async def write(box, root, path, content="z = 3\n"):
    return await box.call(
        {"name": "write_file", "arguments": {"path": path, "content": content}}, turn_for(root)
    )


async def test_the_folder_answer_keeps_the_next_edits_of_that_folder_without_a_question(project):
    events = Answers(Decision(True, folder=True))
    box = Toolbox(project, events)
    assert not (await write(box, project, "src/c.py")).failed
    assert not (await write(box, project, "src/d.py")).failed
    assert len(events.asked) == 1 and events.asked[0].folder == "src/"
    assert Permissions(project).allows("folder:src/")


async def test_another_folder_is_still_asked(project):
    events = Answers(Decision(True, folder=True), Decision(True))
    box = Toolbox(project, events)
    await write(box, project, "src/c.py")
    await write(box, project, "lib/e.py")
    assert len(events.asked) == 2 and not Permissions(project).allows("folder:lib/")


async def test_a_subfolder_is_not_covered_by_its_parent(project):
    events = Answers(Decision(True, folder=True), Decision(True))
    box = Toolbox(project, events)
    await write(box, project, "src/c.py")
    await write(box, project, "src/deep/f.py")
    assert len(events.asked) == 2


async def test_a_deletion_is_asked_each_time_even_in_a_kept_folder(project):
    events = Answers(Decision(True, folder=True), Decision(True))
    box = Toolbox(project, events)
    await write(box, project, "src/c.py")
    outcome = await box.call(
        {"name": "delete_file", "arguments": {"path": "src/c.py"}}, turn_for(project)
    )
    assert not outcome.failed and len(events.asked) == 2
    assert events.asked[1].needs_user is True and events.asked[1].folder == ""


async def test_a_file_in_the_project_root_offers_no_folder(project):
    events = Answers(Decision(True, folder=True))
    box = Toolbox(project, events)
    await write(box, project, "top.py")
    assert events.asked[0].folder == ""
    assert not Permissions(project).allows("folder:.")


async def test_a_rule_that_asks_each_time_is_not_kept_by_a_folder(project):
    events = Answers(Decision(True, folder=True), Decision(True, folder=True))
    box = Toolbox(project, events)
    box.policy = Policy([Rule("ask", "edit", "src/*", "your settings", "src/*")])
    await write(box, project, "src/c.py")
    await write(box, project, "src/d.py")
    assert len(events.asked) == 2 and events.asked[0].asked_by
    assert events.asked[0].folder == "" and not Permissions(project).allows("folder:src/")


async def test_a_file_with_a_warning_is_asked_even_in_a_kept_folder(project, monkeypatch):
    class Warned:
        alerts = ["look-alike"]
        new = []

        def lines(self):
            return ["Warning: a name close to a well-known one"]

        def refusal(self):
            return None

    events = Answers(Decision(True, folder=True), Decision(True))
    box = Toolbox(project, events)
    monkeypatch.setattr(packages, "review_manifest", lambda *args: Warned())
    await write(box, project, "src/c.py")
    await write(box, project, "src/d.py")
    assert len(events.asked) == 2 and events.asked[1].folder == ""
    assert not Permissions(project).allows("folder:src/")


async def test_a_no_keeps_nothing_and_stops_the_edit(project):
    events = Answers(Decision(False, reason="not this one"))
    box = Toolbox(project, events)
    outcome = await write(box, project, "src/c.py")
    assert outcome.failed or outcome.declined
    assert not (project / "src" / "c.py").exists()
    assert not Permissions(project).allows("folder:src/")


async def test_a_path_that_climbs_out_of_the_project_is_refused_before_any_question(project):
    events = Answers(Decision(True, folder=True))
    box = Toolbox(project, events)
    outcome = await write(box, project, "../outside.py")
    assert outcome.failed and events.asked == []
    assert not (project.parent / "outside.py").exists()


async def test_the_folder_rule_is_per_project(project, tmp_path):
    events = Answers(Decision(True, folder=True))
    box = Toolbox(project, events)
    await write(box, project, "src/c.py")
    other = tmp_path / "other"
    (other / "src").mkdir(parents=True)
    assert not Permissions(other).allows("folder:src/")


class Picking:
    """A screen that answers the question with the option of the given key, and shows the options."""

    def __init__(self, key):
        self.state = SimpleNamespace(mode="ask")
        self.key = key
        self.options = []

    def set_title(self, text):
        pass

    def rows(self):
        return 40

    async def choose_async(self, _title, options, **_kwargs):
        self.options = [option.value for option in options]
        return self.key

    async def ask_reason(self, _text):
        return ""


def view_for(key):
    from io import StringIO

    from rich.console import Console

    from anka.cli.ui.agent_view import AgentView

    screen = Picking(key)
    return AgentView(Console(file=StringIO(), width=80), screen), screen


async def test_the_question_offers_the_folder_only_for_a_file_in_a_folder(project):
    view, screen = view_for("no")
    await view.approve(
        Approval("edit", "Create src/c.py?", change=_change(project, "src/c.py"), folder="src/")
    )
    assert "folder" in screen.options
    view, screen = view_for("no")
    await view.approve(Approval("edit", "Create top.py?", change=_change(project, "top.py")))
    assert "folder" not in screen.options


async def test_choosing_the_folder_answer_is_a_yes_that_keeps_the_folder(project):
    view, _ = view_for("folder")
    decision = await view.approve(
        Approval("edit", "Create src/c.py?", change=_change(project, "src/c.py"), folder="src/")
    )
    assert decision.allowed and decision.folder and not decision.always


def _change(root, relative):
    from anka.agent.events import FileChange

    return FileChange(relative, None, b"x = 1\n")
