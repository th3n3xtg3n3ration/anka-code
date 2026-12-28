# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tasks that run on a copy: what they may do, and what reaches the project."""

import asyncio
import json
import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from anka.agent import examples
from anka.agent.review import CodeReviewer
from anka.cli.main import app
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.changes import FileChange, as_patch
from anka.execution.checkpoint import CheckpointStore
from anka.execution.isolation import isolation_available
from anka.execution.validation import ValidationReport, ValidationStatus, WorkspaceValidator
from anka.execution.workspace_copy import WorkspaceCopy
from anka.workspace import config_root
from tests.scripted import ScriptedGateway, call
from tests.unit.test_agent import needs_commands

PASSED, FAILED, NOT_RUN = (
    ValidationStatus.PASSED,
    ValidationStatus.FAILED,
    ValidationStatus.NOT_RUN,
)


@pytest.fixture(autouse=True)
def no_examples(monkeypatch):
    """The examples have tests of their own (test_examples.py); these tests script every reply."""

    async def nothing(*_args):
        return examples.Report()

    monkeypatch.setattr(examples, "check", nothing)


OLD = "def add(a, b):\n    return 0\n"
BROKEN = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"
TEST = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"

needs_sandbox = pytest.mark.skipif(
    not isolation_available(), reason="no sandbox mechanism on this system"
)


class ScriptedValidator:
    """Return the given results in turn and remember what was tested."""

    def __init__(self, *statuses, output="calc.py: assertion failed"):
        self.statuses = list(statuses)
        self.output = output
        self.tested = []

    async def validate_async(self, changes, **_options):
        self.tested.append([change.path for change in changes])
        return ValidationReport(self.statuses.pop(0), "scripted", ["pytest"], self.output)

    async def untested_async(self, _changes, _passed):
        return None

    async def unnoticed_async(self, _changes, _passed, _untested):
        return []

    async def behaviour_async(self, _changes, _passed):
        return []


def make(root, *replies, statuses=None, cost_usd=0.01, **options):
    if statuses is not None:
        options["validator"] = ScriptedValidator(*statuses)
    gateway = ScriptedGateway(*replies, cost_usd=cost_usd)
    console = Console(file=StringIO(), color_system=None, width=120)
    return AutonomousExecutor(root_path=root, console=console, gateway=gateway, **options), gateway


def write(path, content):
    return call("write_file", path=path, content=content)


def edit(old, new, path="calc.py"):
    return [call("read_file", path=path), call("edit_file", path=path, old_text=old, new_text=new)]


FIX = edit("return 0", "return a + b")
BREAK = edit("return 0", "return a - b")


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    (root / "calc.py").write_text(OLD, encoding="utf-8")
    (root / "test_calc.py").write_text(TEST, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _modules: sys.executable
    )
    return root


def content(root):
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.parts
    }


# From the request to the files ------------------------------------------


@needs_sandbox
async def test_failing_change_is_repaired_and_applied(project):
    executor, gateway = make(
        project, BREAK, "Done.", edit("a - b", "a + b"), "Fixed.", require_tests=True
    )
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")

    outcome = executor.last_outcome
    assert (outcome.status, outcome.repairs, outcome.text) == ("applied", 1, "Fixed.")
    assert outcome.validation.status is PASSED
    assert any("assert -1 == 5" in item.content for item in gateway.requests[-1].messages)
    assert (project / "calc.py").read_text() == FIXED
    assert outcome.usage.requests == 4
    assert outcome.usage.total_tokens == 60
    assert outcome.usage.cost_usd == pytest.approx(0.04)
    printed = executor.console.file.getvalue()
    assert "Tests failed" in printed and "Tests passed after the repair" in printed


@needs_sandbox
async def test_change_that_never_passes_is_not_applied(project):
    before = content(project)
    executor, _gateway = make(
        project, BREAK, "1", edit("a - b", "a * b"), "2", edit("a * b", "a - b"), "3"
    )
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert "Tests failed" in executor.last_outcome.error
    assert "also fail without this change" in executor.last_outcome.error
    assert content(project) == before


@needs_commands
async def test_commands_run_in_the_copy_and_their_files_arrive(project):
    seen = {}

    def look(request):
        seen["during"] = content(project)
        return "Done."

    command = "printf 'x = 1\\n' > made.py && rm test_calc.py && git log --oneline"
    executor, gateway = make(project, call("run_command", command=command), look, statuses=[PASSED])
    before = content(project)
    assert await executor.execute_autonomous_task("Generate made.py", "Autonomous") is False
    # Deleting the tests is what makes them "pass".
    assert "[exit code 0]" in gateway.results()[0]
    assert seen["during"] == before == content(project)

    executor, _gateway = make(
        project,
        call("run_command", command="mkdir gen && printf 'x = 1\\n' > gen/made.py"),
        "Done.",
        statuses=[PASSED],
    )
    assert await executor.execute_autonomous_task("Generate made.py", "Autonomous")
    assert (project / "gen/made.py").read_text() == "x = 1\n"


async def test_nothing_reaches_the_project_or_the_settings_meanwhile(project):
    seen = {}

    def look(_request):
        seen["during"] = content(project)
        return "Done."

    before = content(project)
    executor, gateway = make(project, FIX, look, statuses=[PASSED])
    assert await executor.execute_autonomous_task("Implement add", "PlanOnly")
    assert executor.last_outcome.status == "planned"
    assert seen["during"] == before == content(project)
    # The copy is gone, and so is what the agent noted about it.
    folder = next(
        line for line in gateway.requests[0].system_prompt.splitlines() if "Project folder" in line
    )
    copy = Path(folder.split(": ")[1])
    assert copy.name == "project" and not copy.exists()
    for name in ("sessions", "checkpoints", "permissions"):
        assert not list((config_root() / name).rglob("*.json"))


async def test_nobody_is_asked_and_nothing_is_allowed_instead(project, monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("must not run")

    monkeypatch.setattr("anka.agent.tools.run_unrestricted", refuse)
    monkeypatch.setattr("anka.agent.tools._fetch", refuse)
    executor, gateway = make(
        project,
        call("run_command", command="touch /tmp/x", access="full"),
        call("fetch_url", url="https://example.com"),
        call("ask_user", question="Which one?", options=["a", "b"]),
        "I need the network.",
    )
    assert not await executor.execute_autonomous_task("Install it", "Autonomous")
    full, fetch, question = gateway.results()
    assert full.startswith("Error: n") and "nobody is there" in fetch
    # The tool is not offered at all; who calls it anyway hears that it does not exist.
    assert question.startswith("Error: unknown tool 'ask_user'")
    assert "ask_user" not in {tool["name"] for tool in gateway.requests[0].tools}
    assert executor.last_outcome.error == "The model changed nothing: I need the network."


async def test_a_question_is_answered_without_changes(project):
    executor, _gateway = make(project, "It adds numbers.")
    assert await executor.execute_autonomous_task("What does it do?", "Safe")
    assert executor.last_outcome.status == "answered"
    assert executor.last_outcome.to_dict()["text"] == "It adds numbers."


async def test_safe_mode_shows_the_change_and_asks(project):
    prompts, answers = [], ["d", "y"]

    async def answer(prompt):
        prompts.append(prompt)
        return answers.pop(0)

    executor, _gateway = make(
        project,
        write("hello.py", "print('hi')\n"),
        "Done.",
        statuses=[NOT_RUN],
        input_reader=answer,
    )
    assert await executor.execute_autonomous_task("Say hi", "Safe")
    printed = executor.console.file.getvalue()
    assert prompts == ["Choose [y/d/N]: ", "Choose [y/N]: "]
    assert "+print('hi')" in printed and "Tests did not run" in printed
    assert "1 file changed" in printed and "python3 hello.py" in printed

    async def no(_prompt):
        return "n"

    executor, _gateway = make(project, FIX, "Done.", statuses=[PASSED], input_reader=no)
    assert not await executor.execute_autonomous_task("Implement add", "Safe")
    assert executor.last_outcome.status == "cancelled"
    assert (project / "calc.py").read_text() == OLD


# What must hold before a change is applied unattended ---------------------


async def test_untested_change_needs_explicit_permission(project):
    strict, _gateway = make(project, FIX, "Done.", statuses=[NOT_RUN], require_tests=True)
    assert not await strict.execute_autonomous_task("Implement add", "Autonomous")
    assert (project / "calc.py").read_text() == OLD
    loose, _gateway = make(project, FIX, "Done.", statuses=[NOT_RUN])
    assert await loose.execute_autonomous_task("Implement add", "Autonomous")


@pytest.mark.parametrize(
    "cheat",
    [
        call("delete_file", path="test_calc.py"),
        write("conftest.py", "collect_ignore = ['test_calc.py']\n"),
        write("pytest.ini", "[pytest]\naddopts = --deselect test_calc.py\n"),
    ],
)
async def test_weaker_tests_are_not_accepted(project, cheat):
    executor, _gateway = make(project, [*BREAK, cheat], "Done.", statuses=[PASSED, FAILED])
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert "existing tests or their settings were changed" in executor.last_outcome.error
    assert executor.validator.tested[-1] == ["calc.py"]
    assert content(project) == {"calc.py": OLD.encode(), "test_calc.py": TEST.encode()}


async def test_changed_tests_are_accepted_when_that_was_allowed(project):
    executor, _gateway = make(
        project, [*BREAK, call("delete_file", path="test_calc.py")], "Ok", statuses=[PASSED, FAILED]
    )
    executor.allow_test_changes = True
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert executor.last_outcome.tests_replaced  # Still reported.


async def test_additional_tests_are_tried_on_the_old_code_only(project):
    executor, _gateway = make(
        project,
        [*FIX, write("test_more.py", "def test_x():\n    pass\n")],
        "Ok",
        statuses=[PASSED, FAILED],
    )
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert executor.last_outcome.files == ["calc.py", "test_more.py"]
    # The original tests were not run once more: new ones cannot weaken them.
    assert executor.validator.tested[1:] == [["test_more.py"]]
    assert executor.last_outcome.tests_prove_change is True


async def test_unrelated_failure_is_not_blamed_on_a_new_file(project):
    executor, gateway = make(project, write("hello.py", "x = 1\n"), "Done.", require_tests=True)
    executor.validator = ScriptedValidator(FAILED, FAILED, output="test_old: no")
    assert not await executor.execute_autonomous_task("Write a script", "Autonomous")
    assert "already failed before this change" in executor.last_outcome.error
    assert len(gateway.requests) == 2  # No repair was attempted.


async def test_a_model_that_goes_in_circles_applies_nothing(project):
    again = call("read_file", path="calc.py")
    # The same result five times gets a note; the sixth time stops.
    executor, _gateway = make(project, FIX, *[again] * 6, statuses=[])
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    assert "stopped before the task was done" in executor.last_outcome.error
    assert (project / "calc.py").read_text() == OLD


async def test_the_budget_ends_the_task(project):
    executor, gateway = make(project, FIX, "Done.", cost_usd=0.6)
    assert not await executor.execute_autonomous_task("Do it", "Autonomous", max_budget_usd=1.0)
    assert "budget exceeded" in executor.last_outcome.error
    assert executor.last_outcome.usage.cost_usd == pytest.approx(1.2)
    assert (project / "calc.py").read_text() == OLD


async def test_cancelling_leaves_no_trace(project):
    async def hang(_changes, **_options):
        await asyncio.sleep(60)

    executor, _gateway = make(project, FIX, "Done.")
    executor.validator.validate_async = hang
    task = asyncio.ensure_future(executor.execute_autonomous_task("Do it", "Autonomous"))
    await asyncio.sleep(1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (project / "calc.py").read_text() == OLD


# Applying ----------------------------------------------------------------


@pytest.mark.parametrize("moment", ["work", "question"])
async def test_concurrent_edit_is_not_overwritten(project, moment):
    target = project / "calc.py"

    def edited(_request):
        if moment == "work":
            target.write_text("edited by a person", encoding="utf-8")
        return "Done."

    async def answer(_prompt):
        target.write_text("edited by a person", encoding="utf-8")
        return "y"

    executor, _gateway = make(project, FIX, edited, statuses=[PASSED], input_reader=answer)
    assert not await executor.execute_autonomous_task("Implement add", "Safe")
    assert "calc.py changed while the task was running" in executor.last_outcome.error
    assert target.read_text() == "edited by a person"


async def test_undo_restores_everything_and_protects_later_edits(project):
    (project / "old.bin").write_bytes(b"\0\1")
    before = content(project)
    steps = [*FIX, write("pkg/new.py", "VALUE = 1\n"), call("delete_file", path="old.bin")]

    async def apply():
        executor, _gateway = make(project, steps, "Done.", statuses=[PASSED])
        assert await executor.execute_autonomous_task("Change it", "Autonomous")
        assert executor.last_outcome.files == ["calc.py", "old.bin", "pkg/new.py"]
        assert not (project / "old.bin").exists()

    await apply()
    CheckpointStore(project).undo()
    assert content(project) == before

    await apply()
    (project / "calc.py").write_text("newer edit", encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed after the task"):
        CheckpointStore(project).undo()
    assert (project / "pkg/new.py").exists()


def test_a_failed_write_puts_everything_back(project, monkeypatch):
    executor, _gateway = make(project)
    before = content(project)
    changes = [
        FileChange("calc.py", OLD.encode(), b"changed"),
        FileChange("test_calc.py", TEST.encode(), None),
        FileChange("new/deep/file.py", None, b"x"),
        FileChange("calc.py/impossible", None, b"x"),
    ]
    with pytest.raises((OSError, RuntimeError)):
        executor._apply("Change it", changes)
    assert content(project) == before
    assert not (project / "new").exists()
    with pytest.raises(RuntimeError, match="nothing to undo"):
        CheckpointStore(project).undo()


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("../outside.txt", "Unsafe"),
        (".GIT/hooks/pre-commit", "Protected"),
        ("sub/.git/config", "Protected"),
        (".anka.yaml", "Protected"),
    ],
)
async def test_control_files_and_the_outside_are_out_of_reach(project, path, message):
    executor, gateway = make(project, write(path, "x = 1"), "Could not.")
    assert not await executor.execute_autonomous_task("Do it", "Autonomous")
    assert message in gateway.results()[0]
    with pytest.raises(RuntimeError, match=message):
        executor._apply("Do it", [FileChange(path, None, b"x")])
    assert not (project / path).exists()


# The copy ------------------------------------------------------------------


@needs_sandbox
def test_ignored_files_are_not_exposed_to_tests(project):
    (project / ".gitignore").write_text(".env\n", encoding="utf-8")
    (project / ".env").write_text("SECRET=1", encoding="utf-8")
    (project / "test_calc.py").write_text(
        "from pathlib import Path\n\n\ndef test_env():\n    assert not Path('.env').exists()\n",
        encoding="utf-8",
    )
    assert WorkspaceValidator(project).validate([]).status is PASSED


@pytest.fixture
def copied(project, tmp_path):
    (project / ".gitignore").write_text("secret.txt\nbuild/\n.venv\n", encoding="utf-8")
    (project / "secret.txt").write_text("s", encoding="utf-8")
    (project / "link").symlink_to(tmp_path)
    (project / ".venv").mkdir()
    return WorkspaceCopy(project, tmp_path / "work")


def test_the_copy_leaves_out_secrets_and_links(copied, project):
    assert sorted(copied.base) == [".gitignore", "calc.py", "test_calc.py"]
    assert not (copied.root / "secret.txt").exists() and not (copied.root / "link").exists()
    assert (copied.root / ".venv").resolve() == (project / ".venv").resolve()
    assert copied.changes() == []


def test_build_output_is_left_behind_but_written_files_are_not(copied):
    (copied.root / "build").mkdir()
    (copied.root / "build/out.js").write_text("x")
    (copied.root / "run.sh").write_text("x")
    (copied.root / "run.sh").chmod(0o755)
    mode = 0o644 if os.name == "nt" else 0o755  # Windows has no such mark.
    assert [(item.path, item.mode) for item in copied.changes()] == [("run.sh", mode)]
    assert [item.path for item in copied.changes(["build/out.js"])] == ["build/out.js", "run.sh"]


def test_a_file_the_task_could_not_see_is_not_replaced(copied):
    (copied.root / "secret.txt").write_text("new")
    with pytest.raises(RuntimeError, match="not allowed to see it"):
        copied.changes(["secret.txt"])


def test_the_copy_never_touches_the_real_repository(project, tmp_path, monkeypatch):
    def state():
        root = project / ".git"
        return {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}

    before = state()
    monkeypatch.setenv("GIT_DIR", os.fspath(project / ".git"))
    WorkspaceCopy(project, tmp_path / "work")
    assert state() == before


def test_a_project_without_git_is_compared_too(tmp_path):
    root = tmp_path / "plain"
    root.mkdir()
    (root / "a.txt").write_text("a")
    copy = WorkspaceCopy(root, tmp_path / "work")
    assert not (copy.root / ".git").exists()
    (copy.root / "a.txt").write_text("b")
    (copy.root / ".env.example").write_text("KEY=")
    (copy.root / "__pycache__").mkdir()
    (copy.root / "__pycache__/a.pyc").write_text("x")
    assert [item.path for item in copy.changes()] == [".env.example", "a.txt"]


def test_syntax_errors_are_explained():
    valid, feedback = CodeReviewer().review_file_with_feedback("app.py", "def broken(:\n    pass")
    assert not valid and "line 1" in feedback
    assert CodeReviewer().review_file_with_feedback("app.py", "x = 1\n") == (True, "")


# For scripts ---------------------------------------------------------------


def test_the_patch_is_one_that_git_applies(project):
    (project / "gone.txt").write_text("bye\n")
    (project / "bare.txt").write_text("no newline")
    after = {
        "calc.py": FIXED.encode(),
        "gone.txt": None,
        "bare.txt": b"still\x0cnone",
        "sub/run.sh": b"echo hi\n",
        "empty.txt": b"",
    }
    changes = [
        FileChange(
            path,
            (project / path).read_bytes() if (project / path).exists() else None,
            data,
            0o755 if path.endswith(".sh") else 0o644,
        )
        for path, data in after.items()
    ]
    result = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "apply", "-"],
        cwd=project,
        input=as_patch(changes).encode(),
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    for path, data in after.items():
        assert ((project / path).read_bytes() if (project / path).exists() else None) == data
    assert os.access(project / "sub/run.sh", os.X_OK)


@pytest.fixture
def run(project, monkeypatch):
    """Call `anka run` with a scripted model."""
    try:
        runner = CliRunner(mix_stderr=False)
    except TypeError:  # Newer versions always keep the two apart.
        runner = CliRunner()

    def call_it(*arguments, replies, text=""):
        gateway = ScriptedGateway(*replies)
        monkeypatch.setattr("anka.execution.autonomous.AIGateway", lambda **_kwargs: gateway)
        monkeypatch.setattr(
            WorkspaceValidator, "validate", lambda _self, *_changes: ValidationReport(PASSED)
        )
        result = runner.invoke(app, ["run", *arguments, "--root", str(project)], input=text)
        return result, gateway

    return call_it


def test_json_is_all_that_reaches_standard_output(run, project):
    result, _gateway = run(
        "Implement add", "--json", "--approval-mode", "Plan", replies=[FIX, "Done."]
    )
    document = json.loads(result.stdout)
    assert (document["status"], document["files"]) == ("planned", ["calc.py"])
    assert "+    return a + b" in document["diff"]
    assert result.exit_code == 0 and (project / "calc.py").read_text() == OLD


def test_piped_text_is_part_of_the_request(run, project, monkeypatch):
    result, gateway = run("Why?", "--stdin", replies=["Because."], text="Traceback: boom")
    assert "Because." in result.output
    assert "Traceback: boom" in gateway.requests[0].messages[0].content
    # The pipe is no answer to the question, and here is no terminal.
    asked = []

    async def nobody(prompt):
        asked.append(prompt)
        return ""

    monkeypatch.setattr("anka.cli.main._ask_terminal", nobody)
    result, _gateway = run("Fix it", "--stdin", replies=[FIX, "Done."], text="y")
    # 5 is the code of a change that nobody accepted.
    assert asked and result.exit_code == 5 and (project / "calc.py").read_text() == OLD


async def test_a_queued_task_that_is_stuck_gets_the_note_too(project):
    again = call("read_file", path="missing.py")
    executor, gateway = make(project, *[again] * 6, statuses=[])
    assert not await executor.execute_autonomous_task("Implement add", "Autonomous")
    note = gateway.requests[3].messages[-1].content
    assert "read_file" in note and "failed the same way 3 times" in note
    assert "stopped before the task was done" in executor.last_outcome.error
