# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Specs: three files that drive the work, and whose boxes only tested work ticks."""

import asyncio
import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from anka.agent import specs
from anka.agent.engine import TurnReport
from anka.agent.specs import SpecError
from anka.cli import language
from anka.cli.main import app
from anka.cli.specs import progress, run_unattended
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.validation import ValidationReport, ValidationStatus, WorkspaceValidator
from tests.scripted import ScriptedGateway, call
from tests.unit import test_console
from tests.unit.test_console import choosing
from tests.unit.test_unattended import ScriptedValidator

PASSED, FAILED, NOT_RUN = (
    ValidationStatus.PASSED,
    ValidationStatus.FAILED,
    ValidationStatus.NOT_RUN,
)
# The console of the other tests, without a terminal.
console_shell = test_console.console_shell
# The form Kiro writes: numbers with and without a dot, details below, a star for optional.
PLAN = """\
# Implementation Plan

- [ ] 1. Add the function
  - in calc.py, with a test
  - _Requirements: 1.1, 1.2_
- [ ] 2. Report errors
- [x] 2.1 Refuse text
  - _Requirements: 2.1_
- [ ]* 2.2 Property tests
- [-] 2.3 Say which argument was wrong
  - _Requirements: 2.2_
- [ ] a line without a number
"""
REQUIREMENTS = """\
# Requirements Document

### Requirement 1: Adding

**User Story:** As a user, I want sums, so that I can count.

#### Acceptance Criteria

1. WHEN two numbers are given THE SYSTEM SHALL return their sum
"""


def make_spec(root, name="adder", folder=specs.FOLDER, plan=PLAN):
    path = root / folder / name
    path.mkdir(parents=True)
    (path / "requirements.md").write_text(REQUIREMENTS, encoding="utf-8")
    (path / "design.md").write_text("# Design Document\n\nOne function.\n", encoding="utf-8")
    (path / "tasks.md").write_text(plan, encoding="utf-8")
    return specs.find_spec(root, name)


# Names and places -------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["", "..", "../x", "a/b", "a\\b", ".git", ".anka", "/etc", "a b", "x" * 65, "-x", "a.b", "ü"],
)
def test_names_are_one_folder_and_nothing_else(tmp_path, name):
    with pytest.raises(SpecError, match="spec name"):
        specs.checked_name(name)
    with pytest.raises(SpecError):
        specs.find_spec(tmp_path, name)
    with pytest.raises(SpecError):
        specs.open_spec(tmp_path, name)


def test_specs_are_found_in_ankas_folder_and_in_kiros(tmp_path):
    make_spec(tmp_path, "adder")
    make_spec(tmp_path, "from-kiro", folder=".kiro/specs")
    make_spec(tmp_path, "adder", folder=".kiro/specs")  # Anka's own comes first.
    (tmp_path / "specs" / "bad name").mkdir()
    (tmp_path / "specs" / "empty").mkdir()
    found = specs.find_specs(tmp_path)
    assert [(spec.name, spec.relative()) for spec in found] == [
        ("adder", "specs/adder"),
        ("from-kiro", ".kiro/specs/from-kiro"),
    ]
    assert specs.open_spec(tmp_path, "from-kiro").relative() == ".kiro/specs/from-kiro"
    assert specs.open_spec(tmp_path, "new-one").relative() == "specs/new-one"
    assert not (tmp_path / "specs" / "new-one").exists()
    with pytest.raises(SpecError, match="no spec named nope"):
        specs.find_spec(tmp_path, "nope")


@pytest.mark.skipif(os.name == "nt", reason="links need rights on Windows")
def test_links_out_of_the_project_are_not_read(tmp_path):
    root = tmp_path / "project"
    secret = tmp_path / "secret.txt"
    secret.write_text("the key", encoding="utf-8")
    spec = make_spec(root)
    spec.path("design.md").unlink()
    spec.path("design.md").symlink_to(secret)
    with pytest.raises(SpecError, match="link out of the project"):
        specs.task_request(spec, spec.plan().pick())
    outside = tmp_path / "elsewhere"
    make_spec(outside, "theirs")
    (root / ".kiro").mkdir()
    (root / ".kiro" / "specs").symlink_to(outside / "specs")
    assert [item.name for item in specs.find_specs(root)] == ["adder"]


# The task list ----------------------------------------------------------


def test_tasks_are_read_in_the_form_kiro_writes():
    plan = specs.parse_tasks(PLAN)
    assert list(plan.tasks) == ["1", "2", "2.1", "2.2", "2.3"]
    first = plan.tasks["1"]
    assert (first.title, first.done, first.requirements) == (
        "Add the function",
        False,
        ("1.1", "1.2"),
    )
    assert first.details[0] == "in calc.py, with a test"
    assert plan.tasks["2"].parts == ["2.1", "2.2", "2.3"]
    assert plan.tasks["2.1"].done and plan.tasks["2.2"].optional
    assert not plan.tasks["2.3"].done  # "[-]" is in progress, not done.
    assert [task.number for task in plan.steps] == ["1", "2.1", "2.2", "2.3"]
    assert plan.progress == (1, 3) and plan.skipped == 1
    assert plan.pick().number == "1"
    assert plan.pick("2.2").number == "2.2"  # An optional one runs when it is named.
    for number, problem in (("9", "no task 9"), ("2", "sub-tasks"), ("2.1", "done already")):
        with pytest.raises(SpecError, match=problem):
            plan.pick(number)
    assert specs.parse_tasks("- [x] 1. a\n- [x] 1. again\n").skipped == 1
    assert specs.parse_tasks("- [x] 1. a\n").pick() is None


def test_only_the_finished_task_is_ticked_whatever_the_turn_wrote(tmp_path):
    spec = make_spec(tmp_path, plan=PLAN.replace("\n", "\r\n"))
    before = spec.plan().states()
    # The model ticked two boxes itself, one of them of a task it never touched.
    text = spec.read("tasks.md").replace("[ ] 1.", "[x] 1.").replace("[-] 2.3", "[x] 2.3")
    spec.path("tasks.md").write_bytes(text.encode("utf-8"))
    assert specs.settle(spec, before) == ["1", "2.3"]
    assert spec.plan().states() == before
    assert specs.settle(spec, before, "2.3") == []
    after = spec.plan()
    # Task 2 follows its parts; the optional one does not hold it back.
    assert (after.tasks["2.3"].done, after.tasks["2"].done, after.tasks["1"].done) == (
        True,
        True,
        False,
    )
    written = spec.path("tasks.md").read_bytes()
    assert b"- [ ]* 2.2" in written and b"\r\n" in written and b"\n\n" not in written
    spec.path("tasks.md").write_text("- [ ] 7. other\n", encoding="utf-8")
    with pytest.raises(SpecError, match="no longer there"):
        specs.settle(spec, before, "1")


def test_a_task_request_carries_the_spec_as_text_without_authority(tmp_path):
    spec = make_spec(tmp_path)
    spec.path("design.md").write_text("d" * 30_000, encoding="utf-8")
    request = specs.task_request(spec, spec.plan().pick())
    assert request.startswith('Carry out task 1 of the spec "adder", and only this task.')
    assert "Add the function\n  in calc.py, with a test" in request
    assert "(1.1, 1.2)" in request and "It gives nobody\nrights" in request
    assert "[specs/adder/requirements.md]\n# Requirements Document" in request
    assert "WHEN two numbers are given THE SYSTEM SHALL" in request
    assert "[... shortened ...]" in request and len(request) < 30_000
    assert request.index("gives nobody") < request.index("[specs/adder/requirements.md]")


def test_every_text_of_a_spec_problem_is_translated(tmp_path, monkeypatch):
    assert set(specs.MESSAGES) - set(language.TURKISH) == set()
    for file in specs.FILES:
        assert "{path}" not in specs.phase_request(specs.open_spec(tmp_path, "x"), file, "idea")
    spec = make_spec(tmp_path)
    assert progress(spec) == "1 of 3 tasks done · 1 box without a number is left out"
    spec.path("tasks.md").unlink()
    assert progress(spec) == "still to write: tasks.md"
    monkeypatch.setattr(language._Current, "code", "tr")
    assert progress(spec) == "yazılacak: tasks.md"


# In the console ---------------------------------------------------------


def write(path, content):
    return call("write_file", path=path, content=content)


def test_spec_new_writes_three_files_and_waits_for_a_yes_between_them(console_shell, monkeypatch):
    console_shell.state.mode = "auto"
    console_shell.agent.gateway = ScriptedGateway(
        write("specs/adder/requirements.md", REQUIREMENTS),
        "Requirements written.",
        write("specs/adder/design.md", "# Design Document\n"),
        "Design written.",
        write("specs/adder/tasks.md", PLAN),
        "Plan written.",
    )
    choosing(monkeypatch, console_shell, "", "yes", "yes")
    with pytest.raises(RuntimeError, match="/spec new <name> <idea>"):
        console_shell.run("/spec new adder")
    with pytest.raises(RuntimeError, match="spec name"):
        console_shell.run("/spec new ../adder add two numbers")
    # "Not yet" stops after the first file; nothing else was asked of the model.
    printed = console_shell.run("/spec new adder add two numbers")
    assert "specs/adder/requirements.md" in printed and "goes on with design.md" in printed
    assert len(console_shell.agent.gateway.requests) == 2
    asked = console_shell.agent.gateway.requests[0].messages[-1].content
    assert "WHEN <event or condition> THE SYSTEM SHALL" in asked
    assert asked.endswith("The feature: add two numbers")
    assert sorted(path.name for path in Path("specs/adder").iterdir()) == ["requirements.md"]
    # The same command goes on with what is missing.
    printed = console_shell.run("/spec new adder")
    assert "4 tasks" in printed and "The spec is ready" in printed
    assert Path("specs/adder/tasks.md").read_text(encoding="utf-8") == PLAN
    assert "1 of 3 tasks done" in console_shell.run("/spec list")
    with pytest.raises(RuntimeError, match="has its three files"):
        console_shell.run("/spec new adder")


def test_plan_mode_still_asks_before_each_spec_file(console_shell, monkeypatch):
    console_shell.state.mode = "plan"
    console_shell.agent.gateway = ScriptedGateway(
        write("specs/adder/requirements.md", REQUIREMENTS), "Stopped."
    )
    asked = []

    async def approve(approval):
        asked.append(approval.title)
        return type("Decision", (), {"allowed": False, "always": False, "reason": ""})()

    monkeypatch.setattr(console_shell.view, "approve", approve)
    printed = console_shell.run("/spec new adder add two numbers")
    assert asked == ["Create specs/adder/requirements.md?"]
    assert "was not written" in printed and not Path("specs").exists()


def run_task(shell, monkeypatch, status, *replies, command="/spec run adder"):
    """Run a task of the spec in ``shell``'s folder with scripted tests."""

    async def validate(changes, *more, **_options):
        # Asked about the project as it was before, the tests passed.
        result = PASSED if changes and not more else status
        return ValidationReport(result, "no test command was found", ["pytest"], "boom")

    monkeypatch.setattr(shell.validator, "validate_async", validate)
    shell.state.mode = "auto"
    shell.agent.gateway = ScriptedGateway(*replies)
    return shell.run(command)


def test_spec_run_ticks_the_box_only_when_the_tests_pass(console_shell, monkeypatch):
    spec = make_spec(Path.cwd())
    assert "No specs" not in console_shell.run("/spec")
    work = write("calc.py", "def add(a, b):\n    return a + b\n")
    cheat = [
        call("read_file", path="specs/adder/tasks.md"),
        write("specs/adder/tasks.md", PLAN.replace("[ ] 1.", "[x] 1.")),
    ]
    monkeypatch.setattr(console_shell.agent, "max_repairs", 0)
    printed = run_task(console_shell, monkeypatch, FAILED, work, cheat, "Done.")
    assert "Task 1 stays open: the tests fail" in printed and "opened again: 1" in printed
    assert not spec.plan().tasks["1"].done
    assert specs.load_state(spec)["tasks"]["1"]["failed"] is True

    # A turn that changes nothing proves nothing; the user is asked, and says no.
    choosing(monkeypatch, console_shell, "")
    printed = run_task(console_shell, monkeypatch, PASSED, "Nothing to do.")
    assert "Task 1 stays open: nothing was changed" in printed
    assert not spec.plan().tasks["1"].done

    sent = []
    printed = run_task(
        console_shell,
        monkeypatch,
        PASSED,
        lambda request: sent.append(request.messages[-1].content) or write("b.py", "B = 1\n"),
        "Done.",
    )
    assert "Task 1 is done and ticked" in printed and "2 of 3 tasks done" in printed
    assert spec.plan().tasks["1"].done
    assert specs.load_state(spec)["tasks"]["1"]["files"] == ["b.py"]
    assert sent[0].startswith('Carry out task 1 of the spec "adder"')
    assert "[specs/adder/design.md]" in sent[0]


def test_untested_work_is_ticked_only_after_a_yes(console_shell, monkeypatch):
    spec = make_spec(Path.cwd())
    choosing(monkeypatch, console_shell, "", "yes")
    printed = run_task(console_shell, monkeypatch, NOT_RUN, write("a.py", "A = 1\n"), "Done.")
    assert "Task 1 stays open: no test command was found" in printed
    assert not spec.plan().tasks["1"].done
    run_task(console_shell, monkeypatch, NOT_RUN, write("b.py", "B = 1\n"), "Done.")
    assert spec.plan().tasks["1"].done


def test_spec_run_all_goes_on_until_a_task_stays_open(console_shell, monkeypatch):
    spec = make_spec(Path.cwd(), plan="- [ ] 1. one\n- [ ] 2. two\n- [ ]* 3. maybe\n")
    printed = run_task(
        console_shell,
        monkeypatch,
        PASSED,
        write("a.py", "A = 1\n"),
        "One.",
        write("b.py", "B = 1\n"),
        "Two.",
        command="/spec run adder --all",
    )
    assert "Every task of adder is done." in printed
    assert spec.plan().states() == {"1": True, "2": True, "3": False}
    console_shell.state.mode = "plan"
    with pytest.raises(RuntimeError, match="Plan mode changes nothing"):
        console_shell.run("/spec run adder 3")
    with pytest.raises(RuntimeError, match="no spec named other"):
        console_shell.run("/spec run other")
    with pytest.raises(RuntimeError, match="Use /spec new"):
        console_shell.run("/spec delete adder")


# Unattended -------------------------------------------------------------


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _modules: sys.executable
    )
    return root


def unattended(spec, *replies, statuses, cost_usd=0.01, **options):
    console = Console(file=StringIO(), color_system=None, width=120)
    gateway = ScriptedGateway(*replies, cost_usd=cost_usd)
    validator = ScriptedValidator(*statuses)

    def make_executor():
        executor = AutonomousExecutor(
            root_path=spec.root,
            console=console,
            gateway=gateway,
            validator=validator,
            require_tests=True,
        )
        executor.max_repairs, executor.attempts = 0, 1
        return executor

    done = asyncio.run(run_unattended(spec, console, make_executor, **options))
    return done, console.file.getvalue(), gateway


def test_unattended_tasks_run_one_at_a_time_and_stop_at_a_failure(project):
    spec = make_spec(project, plan="- [ ] 1. one\n- [ ] 2. two\n- [ ] 3. three\n")
    done, printed, gateway = unattended(
        spec,
        # The model ticks boxes itself, also that of a task nobody worked on.
        [write("a.py", "A = 1\n"), call("read_file", path="specs/adder/tasks.md")],
        write("specs/adder/tasks.md", "- [x] 1. one\n- [ ] 2. two\n- [x] 3. three\n"),
        "One.",
        write("b.py", "B = 1\n"),
        "Two.",
        statuses=[PASSED, FAILED, PASSED],
        everything=True,
    )
    assert not done and "Task 2 stays open." in printed
    assert "Task 1 is done and ticked" in printed and "opened again: 3" in printed
    assert spec.plan().states() == {"1": True, "2": False, "3": False}
    assert (project / "a.py").is_file() and not (project / "b.py").exists()
    records = specs.load_state(spec)["tasks"]
    assert records["1"]["files"] == ["a.py"] and records["1"]["added"] == 1
    assert records["2"]["failed"] is True and "1" in records and "3" not in records
    first = gateway.requests[0].messages[-1].content
    assert "Nobody can answer questions" in first and 'task 1 of the spec "adder"' in first


def test_an_unattended_run_stays_within_its_budget_and_ticks_what_it_applied(project):
    spec = make_spec(project, plan="- [ ] 1. one\n- [ ] 2. two\n")
    done, printed, _gateway = unattended(
        spec,
        write("a.py", "A = 1\n"),
        "One.",
        statuses=[PASSED, PASSED],
        everything=True,
        budget_usd=0.02,
        cost_usd=0.01,
    )
    assert not done and "The budget is used up" in printed
    assert spec.plan().states() == {"1": True, "2": False}


def test_anka_spec_at_the_command_line(project, monkeypatch):
    runner = CliRunner()
    monkeypatch.setenv("COLUMNS", "200")
    listed = runner.invoke(app, ["spec", "list", "--root", str(project)])
    assert listed.exit_code == 0 and "No specs yet" in listed.output
    make_spec(project, plan="- [ ] 1. one\n")
    listed = runner.invoke(app, ["spec", "list", "--root", str(project)])
    assert "adder" in listed.output and "0 of 1 tasks done" in listed.output
    for arguments, problem in (
        (["../adder"], "spec name"),
        (["nope"], "no spec named nope"),
        (["adder", "--task", "4"], "no task 4"),
    ):
        result = runner.invoke(app, ["spec", "run", *arguments, "--root", str(project)])
        assert result.exit_code == 1 and problem in result.output
    result = runner.invoke(app, ["spec", "run", "adder", "--task", "1", "--all"])
    assert result.exit_code == 2


def test_a_stopped_task_ticks_nothing(console_shell, monkeypatch):
    spec = make_spec(Path.cwd(), plan="- [ ] 1. one\n- [ ] 2. two\n")
    console_shell.state.mode = "auto"

    async def stopped_with_esc(_text, mode="", typed=None):
        spec.path("tasks.md").write_text("- [x] 1. one\n- [x] 2. two\n", encoding="utf-8")
        raise asyncio.CancelledError

    monkeypatch.setattr(console_shell, "_run_agent", stopped_with_esc)
    with pytest.raises(asyncio.CancelledError):
        console_shell.run("/spec run adder --all")
    assert spec.plan().states() == {"1": False, "2": False}


def test_spec_update_redoes_only_the_tasks_of_the_changed_requirement(console_shell, monkeypatch):
    spec = make_spec(
        Path.cwd(),
        # Task 1 serves requirement 2, which does not change; task 2 follows nothing changed.
        plan="- [x] 1. Show it\n  - _Requirements: 2.1_\n- [x] 2. Add the function\n  - _Requirements: 1.1_\n",
    )
    two = REQUIREMENTS + (
        "\n### Requirement 2: Showing\n\n**User Story:** As a user, I want to see it.\n\n"
        "#### Acceptance Criteria\n\n1. WHEN asked THE SYSTEM SHALL show it\n"
    )
    spec.path(specs.REQUIREMENTS).write_text(two, encoding="utf-8")
    write("calc.py", "def add(a, b):\n    return a + b\n")
    plan = spec.plan()
    for number in ("1", "2"):
        specs.record_task(spec, plan.tasks[number], True, files=["calc.py"], tests=["pytest"])
    kept = specs.load_state(spec)["tasks"]["1"]
    # Nothing changed yet: there is nothing to redo.
    assert "Nothing changed" in console_shell.run("/spec update adder")

    spec.path(specs.REQUIREMENTS).write_text(
        two.replace("return their sum", "return their total"), encoding="utf-8"
    )
    choosing(monkeypatch, console_shell, "")
    run_task(console_shell, monkeypatch, PASSED, command="/spec update adder")
    assert "return their sum" in specs.load_state(spec)["tasks"]["2"]["requirements"]["1"]["text"]

    sent = []
    choosing(monkeypatch, console_shell, "yes")
    printed = run_task(
        console_shell,
        monkeypatch,
        PASSED,
        lambda request: sent.append(request.messages[-1].content) or write("calc.py", "T = 1\n"),
        "Done.",
        command="/spec update adder",
    )
    assert "Requirement 1 changed" in printed and "Task 2 is done and ticked" in printed
    assert "return their total" in sent[0] and "It said:" in sent[0]
    assert "Task 1 is done" not in printed
    records = specs.load_state(spec)["tasks"]
    assert records["1"] == kept  # The task that did not change is not touched.
    assert "return their total" in records["2"]["requirements"]["1"]["text"]


def test_check_text_lists_gaps_and_changes_nothing(console_shell, monkeypatch):
    spec = make_spec(Path.cwd())
    before = spec.read(specs.REQUIREMENTS)
    asked = []

    async def ask(system, text):
        asked.append((system, text))
        answer = (
            '[{"requirement": "1", "kind": "missing", "text": "IF the sum overflows THEN ..."}]'
        )
        return answer, 0.01

    monkeypatch.setattr("anka.cli.shell.make_ask", lambda _gateway, _model: ask)
    printed = console_shell.run("/spec check-text adder")
    assert len(asked) == 1 and "[specs/adder/requirements.md]" in asked[0][1]
    assert "Requirement 1: Missing case" in printed and "IF the sum overflows" in printed
    assert spec.read(specs.REQUIREMENTS) == before
    assert specs.spec_map(Path.cwd(), spec)["gaps"][0]["kind"] == "missing"


BUG_TEXT = """\
# Bug Requirements

## Now
The sum of an empty list is None.

## Should be

### Requirement 1: Empty sums

**User Story:** As a user, I want 0 for an empty list, so that I can add nothing.

#### Acceptance Criteria

1. WHEN the list is empty THE SYSTEM SHALL return 0

## Must stay as it is

### Requirement 2: Sums of numbers

#### Acceptance Criteria

1. WHEN the list is [1, 2] THE SYSTEM SHALL return 3
"""


def test_a_bug_spec_is_three_files_with_the_same_steps(console_shell, monkeypatch):
    choosing(monkeypatch, console_shell, "yes")
    printed = run_task(
        console_shell,
        monkeypatch,
        PASSED,
        write("specs/emptysum/requirements.md", BUG_TEXT),
        "Done.",
        command="/spec bug emptysum the sum of an empty list is None",
    )
    assert "requirements.md" in printed
    spec = specs.find_spec(Path.cwd(), "emptysum")
    assert spec.missing() == []
    plan = spec.plan()
    assert [task.number for task in plan.steps] == ["1", "2", "3"]
    assert plan.tasks["1"].needs == () and "fails now" in plan.tasks["1"].title
    assert plan.tasks["2"].needs == ("1",) and plan.tasks["3"].needs == ("2",)
    states = {item["n"]: item["tasks"] for item in specs.spec_map(Path.cwd(), spec)["requirements"]}
    assert states == {"1": ["1", "2"], "2": ["3"]}
    with pytest.raises(RuntimeError, match="Usage"):
        console_shell.run("/spec bug onlyname")


def test_a_comment_is_answered_by_a_change_of_its_file_only(console_shell, monkeypatch):
    spec = make_spec(Path.cwd())
    printed = console_shell.run("/spec comment adder tasks.md 1 split this into two steps")
    assert "is kept" in printed
    listed = console_shell.run("/spec comments adder")
    assert "split this into two steps" in listed and "tasks.md:1" in listed
    asked = []

    async def fake_agent(request, mode="", typed=""):
        asked.append((request, mode))
        write("specs/adder/tasks.md", PLAN.replace("- [ ] 2.", "- [ ] 2a."))
        return TurnReport(status="done", changed=["specs/adder/tasks.md"])

    monkeypatch.setattr(console_shell, "_run_agent", fake_agent)
    console_shell.run("/spec send adder")
    assert asked and asked[0][1] == "ask"  # Every edit of a comment is asked about first.
    assert "split this into two steps" in asked[0][0]
    assert "specs/adder/tasks.md" in asked[0][0]
    assert specs.open_comments(spec) == []
    assert specs.spec_map(Path.cwd(), spec)["comments"][0]["state"] == "answered"

    console_shell.run("/spec comment adder tasks.md 1 one more")
    monkeypatch.setattr(
        console_shell,
        "_run_agent",
        lambda *_a, **_k: asyncio.sleep(0, TurnReport(status="declined")),
    )
    printed = console_shell.run("/spec send adder")
    assert "stay open" in printed
    assert len(specs.open_comments(spec)) == 1


def test_anka_spec_update_redoes_only_the_tasks_finished_with_the_old_words(project, monkeypatch):
    from anka.execution.validation import ValidationReport

    spec = make_spec(
        project,
        plan="- [x] 1. one\n  - _Requirements: 1.1_\n- [x] 2. two\n  - _Requirements: 1.1_\n",
    )
    for number in ("1", "2"):
        specs.record_task(spec, spec.plan().tasks[number], True, files=[], tests=["test_adder"])
    spec.path("requirements.md").write_text(
        REQUIREMENTS.replace("I want sums", "I want two sums"), encoding="utf-8"
    )
    assert [task.number for task in specs.redo_list(spec)[0]] == ["1", "2"]
    gateway = ScriptedGateway(write("a.py", "A = 2\n"), "One.", write("b.py", "B = 2\n"), "Two.")
    monkeypatch.setattr("anka.execution.autonomous.AIGateway", lambda **_kwargs: gateway)
    report = ValidationReport(PASSED, "scripted", ["pytest"], "")
    monkeypatch.setattr(WorkspaceValidator, "validate", lambda _self, *_a, **_k: report)
    runner = CliRunner()
    result = runner.invoke(app, ["spec", "update", "adder", "--root", str(project)])
    assert result.exit_code == 0, result.output
    assert "2 tasks redone." in result.output
    assert specs.redo_list(spec) == ([], [])
    records = specs.load_state(spec)["tasks"]
    assert records["1"]["files"] == ["a.py"] and records["2"]["files"] == ["b.py"]
    assert not any("running" in record for record in records.values())
    assert spec.plan().states() == {"1": True, "2": True}
    again = runner.invoke(app, ["spec", "update", "adder", "--root", str(project)])
    assert again.exit_code == 0 and "Nothing changed since the tasks were finished." in again.output
