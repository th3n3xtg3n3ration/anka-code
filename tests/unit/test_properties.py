# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Requirements checked with generated inputs: a property must fail for changed code to count."""

import asyncio
import importlib
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from anka.agent import properties
from anka.agent.properties import (
    BUDGET,
    FAILS,
    HOLDS,
    NOT_CHECKABLE,
    NOT_CHECKED,
    PROVES_NOTHING,
    TIMED_OUT,
)
from anka.agent.property_mutants import python_mutants
from anka.agent.specs import Spec
from anka.gateway import GatewayResponse
from tests.unit import test_console

# The console of the other tests, without a terminal.
console_shell = test_console.console_shell
NODE = shutil.which("node")
GO = shutil.which("go")

REQUIREMENTS = """\
# Requirements Document

## Requirements

### Requirement 1: Adults

**User Story:** As a user, I want adults, so that I can join.

#### Acceptance Criteria

1. WHEN the age is 18 or more THE SYSTEM SHALL accept it

### Requirement 2: Sums

**User Story:** As a user, I want sums.

#### Acceptance Criteria

1. WHEN two numbers are given THE SYSTEM SHALL return their sum
"""


def make_spec(tmp_path: Path, files: dict, requirements: str = "") -> Spec:
    """A project with the given files, and a spec whose design names them."""
    root = tmp_path / "project"
    folder = root / "specs" / "adults"
    folder.mkdir(parents=True)
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    (folder / "requirements.md").write_text(requirements or REQUIREMENTS_ONE, encoding="utf-8")
    named = "\n".join(f"- {name}: the check" for name in files)
    (folder / "design.md").write_text(
        f"# Design Document\n\n## Files to Touch\n{named}\n", encoding="utf-8"
    )
    return Spec("adults", root, folder)


REQUIREMENTS_ONE = REQUIREMENTS.split("### Requirement 2")[0]
ADULT = {"adult.py": "def is_adult(age):\n    return age >= 18\n"}
SUMS = {"sums.py": "def total(xs):\n    return sum(xs) + (1 if len(xs) > 2 else 0)\n"}
STRONG = """\
from anka_property import forall, integers
from adult import is_adult


def test_requirement_1():
    forall(integers(0, 120), lambda age: is_adult(age) == (age >= 18))
"""
WEAK = """\
from anka_property import forall, integers


def test_requirement_1():
    forall(integers(0, 120), lambda age: True)
"""
SUM_TEST = """\
from anka_property import forall, lists, integers
from sums import total


def test_requirement_1():
    forall(lists(integers(-9, 9), max_size=8), lambda xs: total(xs) == sum(xs))
"""


def fenced(code: str, tag: str = "python") -> str:
    return f"Here is the test:\n```{tag}\n{code}```\n"


def scripted(*answers, cost=0.0):
    """A model that answers in turn; it keeps every question it was asked."""
    asked = []

    async def ask(system, text):
        asked.append(text)
        return answers[len(asked) - 1], cost

    ask.asked = asked
    return ask


def local_run(argv, cwd, env, cancelled):
    """Run a command for real, without the sandbox; a cancelled run is ended."""
    process = subprocess.Popen(
        argv,
        cwd=cwd,
        env={**os.environ, **env},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    started = time.monotonic()
    while True:
        try:
            output, _ = process.communicate(timeout=0.1)
            return process.returncode, output
        except subprocess.TimeoutExpired:
            if cancelled.is_set():
                process.kill()
                process.communicate()
                return None, ""
            if time.monotonic() - started > 120:
                process.kill()
                process.communicate()
                return None, ""


def check(spec, ask, run=local_run, **options):
    return asyncio.run(properties.check(spec, ask, run, python=sys.executable, **options))


def test_requirements_are_read_with_their_text():
    found = properties.requirements(
        "### Requirement 1: Adding\n\n**User Story:** x\n\n1. WHEN a THEN b\n\n"
        "## Assumptions\nnone\n### Requirement 2: Sub\ntext\n"
    )
    assert [(item.number, item.title) for item in found] == [("1", "Adding"), ("2", "Sub")]
    assert found[0].body == "**User Story:** x\n\n1. WHEN a THEN b"
    assert found[1].body == "text"


def test_a_property_that_holds_for_changed_code_too_is_taken_for_holds(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    ask = scripted(fenced(STRONG))
    [outcome] = check(spec, ask, only="1").outcomes
    assert outcome.verdict == HOLDS
    assert outcome.caught >= 1 and outcome.tried >= outcome.caught
    assert len(ask.asked) == 1
    assert (spec.folder / "properties" / "test_requirement_1.py").read_text().startswith("from")
    stored = properties.load(spec)
    assert stored.results[0]["verdict"] == HOLDS
    assert stored.checked_at and stored.requirements and "adult.py" in stored.code
    assert not properties.out_of_date(spec, stored)


def test_a_failing_input_is_made_smaller_and_named(tmp_path):
    spec = make_spec(tmp_path, SUMS)
    [outcome] = check(spec, scripted(fenced(SUM_TEST)), only="1").outcomes
    assert outcome.verdict == FAILS
    # Three is the smallest list the bug needs, and each number is made as small as it can be.
    assert outcome.input == "[0, 0, 0]"
    assert properties.load(spec).results[0]["input"] == "[0, 0, 0]"


def test_a_property_that_proves_nothing_is_written_once_more(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    ask = scripted(fenced(WEAK), fenced(STRONG))
    [outcome] = check(spec, ask, only="1").outcomes
    assert outcome.verdict == HOLDS
    assert len(ask.asked) == 2
    assert "proves nothing" in ask.asked[1]
    assert "adult.py" in ask.asked[1]


def test_a_property_that_still_proves_nothing_is_not_called_holds(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    [outcome] = check(spec, scripted(fenced(WEAK), fenced(WEAK)), only="1").outcomes
    assert outcome.verdict == PROVES_NOTHING
    assert outcome.verdict != HOLDS


def test_a_requirement_that_cannot_be_checked_says_why(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    answer = "NOT CHECKABLE: it is about how the form looks"
    [outcome] = check(spec, scripted(answer), only="1").outcomes
    assert outcome.verdict == NOT_CHECKABLE
    assert "looks" in outcome.why


def test_a_run_that_times_out_is_not_holds(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    [outcome] = check(spec, scripted(fenced(STRONG)), lambda *args: (None, ""), only="1").outcomes
    assert outcome.verdict == TIMED_OUT
    assert outcome.verdict != HOLDS


def test_a_test_that_errors_is_not_taken_for_a_failure(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    broken = (
        "from anka_property import forall\nfrom adult import nothing_here\n\n\n"
        "def test_requirement_1():\n    forall(None, None)\n"
    )
    [outcome] = check(spec, scripted(fenced(broken)), only="1").outcomes
    assert outcome.verdict == NOT_CHECKABLE
    assert outcome.input == ""


def test_plus_and_minus_and_off_by_one_are_changed_too(tmp_path):
    code = {"calc.py": "def add(a, b):\n    return a + b\n\n\ndef limit():\n    return 10\n"}
    test = (
        "from anka_property import forall, integers\nfrom calc import add, limit\n\n\n"
        "def test_requirement_1():\n    assert limit() == 10\n"
        "    forall(integers(-9, 9), lambda a: add(a, 1) == a + 1)\n"
    )
    spec = make_spec(tmp_path, code)
    [outcome] = check(spec, scripted(fenced(test)), only="1").outcomes
    assert outcome.verdict == HOLDS
    assert outcome.caught >= 2


def test_empty_return_and_name_changes_are_tried(tmp_path):
    spec = make_spec(tmp_path, {"name.py": 'def name():\n    return "anka"\n'})
    test = "from name import name\n\n\ndef test_requirement_1():\n    assert name() == 'anka'\n"
    [outcome] = check(spec, scripted(fenced(test)), only="1").outcomes
    assert outcome.verdict == HOLDS


def test_python_mutants_are_each_a_changed_copy_that_compiles():
    source = b"def f(a, b):\n    if a >= 18:\n        return a + b\n    return 10\n"
    texts = {(item.line, item.now) for item in python_mutants("f.py", source)}
    assert (3, "return a - b") in texts
    assert (2, "if a >= 19:") in texts
    assert (4, "return 0") in texts and (4, "return 11") in texts


def test_the_budget_stops_the_run_and_the_rest_is_not_checked(tmp_path):
    spec = make_spec(tmp_path, ADULT, requirements=REQUIREMENTS)
    ask = scripted(fenced(STRONG), fenced(STRONG), cost=2.0)
    report = check(spec, ask, budget_usd=1.0)
    first, second = report.outcomes
    assert first.verdict == HOLDS
    assert second.verdict == NOT_CHECKED and second.why == BUDGET
    assert report.spent == 2.0
    assert len(ask.asked) == 1
    assert properties.load(spec).spent == 2.0


def test_a_test_that_is_cancelled_ends_its_process(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    started, cancelled, finished = threading.Event(), threading.Event(), threading.Event()

    def blocking(argv, cwd, env, stop):
        started.set()
        while not stop.wait(0.01):
            pass
        cancelled.set()
        finished.set()
        return None, ""

    async def main():
        task = asyncio.ensure_future(
            properties.check(spec, scripted(fenced(STRONG)), blocking, python=sys.executable)
        )
        await asyncio.to_thread(started.wait, 30)
        assert not task.done()  # The event loop goes on while the test runs.
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.to_thread(finished.wait, 30)

    asyncio.run(main())
    assert cancelled.is_set()


def test_a_changed_requirement_or_code_file_makes_the_check_out_of_date(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    check(spec, scripted(fenced(STRONG)), only="1")
    stored = properties.load(spec)
    assert not properties.out_of_date(spec, stored)
    (spec.root / "adult.py").write_text(
        "def is_adult(age):\n    return age > 18\n", encoding="utf-8"
    )
    assert properties.out_of_date(spec, stored)


def test_a_project_without_a_known_runner_says_so_for_each_requirement(tmp_path):
    spec = make_spec(tmp_path, {"lib.rs": "fn main() {}\n"})
    report = check(spec, scripted(), only="")
    assert [item.verdict for item in report.outcomes] == [NOT_CHECKABLE]
    assert "Python, JavaScript" in report.outcomes[0].why


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_javascript_holds_and_its_failing_input_is_made_smaller(tmp_path):
    code = {"adult.mjs": "export function isAdult(age) {\n  return age >= 18;\n}\n"}
    spec = make_spec(tmp_path, code)
    (spec.root / "package.json").write_text('{"name": "adults"}\n', encoding="utf-8")
    test = (
        'import { test } from "node:test";\n'
        'import { forall, integers } from "./anka_property.mjs";\n'
        'import { isAdult } from "../adult.mjs";\n\n'
        'test("requirement 1", () => {\n'
        "  forall(integers(0, 20), (age) => isAdult(age) === (age >= 18));\n"
        "});\n"
    )
    [holds] = check(spec, scripted(fenced(test, "js")), only="1").outcomes
    assert holds.verdict == HOLDS
    (spec.root / "adult.mjs").write_text(
        "export function isAdult(age) {\n  return age > 18;\n}\n", encoding="utf-8"
    )
    [fails] = check(spec, scripted(fenced(test, "js")), only="1").outcomes
    assert fails.verdict == FAILS
    assert fails.input == "18"


@pytest.mark.skipif(GO is None, reason="go is not installed")
def test_go_holds_and_its_failing_input_is_made_smaller(tmp_path):
    code = {"adult.go": "package adult\n\nfunc IsAdult(age int) bool {\n\treturn age >= 18\n}\n"}
    spec = make_spec(tmp_path, code)
    (spec.root / "go.mod").write_text("module example.com/adults\n\ngo 1.21\n", encoding="utf-8")
    test = (
        'package anka_properties\n\nimport (\n\t"testing"\n\n'
        '\t"example.com/adults"\n)\n\n'
        "func TestRequirement1(t *testing.T) {\n"
        "\tInts(t, 0, 20, func(age int) bool { return adult.IsAdult(age) == (age >= 18) })\n}\n"
    )
    [holds] = check(spec, scripted(fenced(test, "go")), only="1").outcomes
    assert holds.verdict == HOLDS
    (spec.root / "adult.go").write_text(
        "package adult\n\nfunc IsAdult(age int) bool {\n\treturn age > 18\n}\n", encoding="utf-8"
    )
    [fails] = check(spec, scripted(fenced(test, "go")), only="1").outcomes
    assert fails.verdict == FAILS
    assert fails.input == "18"


def test_the_listing_and_the_desktop_show_the_last_check(tmp_path):
    from anka.cli.specs import checks_summary, progress
    from anka.screen.data import _properties

    spec = make_spec(tmp_path, ADULT)
    spec.path("tasks.md").write_text("- [ ] 1. Add it\n", encoding="utf-8")
    assert checks_summary(spec) == ""
    check(spec, scripted(fenced(STRONG)), only="1")
    assert "holds" in progress(spec)
    data = _properties(spec)
    assert data["out_of_date"] is False and data["checked_at"]
    assert (data["results"][0]["number"], data["results"][0]["verdict"]) == ("1", HOLDS)
    (spec.root / "adult.py").write_text(
        "def is_adult(age):\n    return age > 18\n", encoding="utf-8"
    )
    assert "out of date" in checks_summary(spec)
    assert "holds" not in checks_summary(spec)


def test_only_a_holding_requirement_is_shown_with_a_tick():
    from io import StringIO

    from rich.console import Console

    from anka.cli.specs import show_checks

    slow = properties.Outcome("1", "Adults", TIMED_OUT, "the test did not finish in time")
    failing = properties.Outcome("2", "Sums", FAILS, input="[0, 0, 0]")
    out = StringIO()
    show_checks(Console(file=out, width=200, color_system=None), [slow, failing])
    text = out.getvalue()
    assert "holds" not in text
    assert "timed out" in text and "✓" not in text
    assert "Requirement 2 fails for: [0, 0, 0]" in text


def test_the_cli_command_checks_and_prints_the_result(tmp_path, monkeypatch):
    cli = importlib.import_module("anka.cli.main")
    from anka.execution.validation import WorkspaceValidator
    from tests.scripted import ScriptedGateway

    spec = make_spec(tmp_path, ADULT)
    monkeypatch.chdir(spec.root)
    monkeypatch.setattr(properties, "sandboxed", local_run)
    monkeypatch.setattr(properties, "isolation_available", lambda: True)
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda *a, **k: sys.executable
    )
    monkeypatch.setattr(cli, "CredentialManager", lambda: None)
    gateway = ScriptedGateway(fenced(STRONG), cost_usd=0.25)
    monkeypatch.setattr(cli, "AIGateway", lambda credential_manager=None: gateway)
    result = CliRunner().invoke(cli.app, ["spec", "check", "adults", "--requirement", "1"])
    assert result.exit_code == 0, result.output
    assert "Requirement 1 holds" in result.output
    assert "Spent $0.2500 of the $5 budget" in result.output
    bad = CliRunner().invoke(cli.app, ["spec", "check", "adults", "--budget", "0"])
    assert bad.exit_code != 0


def test_the_console_spec_check_runs_the_same_check(console_shell, monkeypatch, tmp_path):
    from anka.execution.validation import WorkspaceValidator

    spec = make_spec(Path(console_shell.root_path).parent, ADULT)
    monkeypatch.setattr(properties, "sandboxed", local_run)
    monkeypatch.setattr(properties, "isolation_available", lambda: True)
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda *a, **k: sys.executable
    )
    gateway = GatewayResponse(
        text=fenced(STRONG), model_name="scripted", prompt_tokens=1, completion_tokens=1
    )

    class Answers:
        async def execute_request(self, request):
            return gateway

        def default_model(self):
            return "scripted"

    console_shell.gateway = Answers()
    printed = console_shell.run("/spec check adults")
    assert "Requirement 1 holds" in printed
    assert spec.name == "adults"
