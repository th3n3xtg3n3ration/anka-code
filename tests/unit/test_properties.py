"""Requirements checked with generated inputs: a property must fail for changed code to count."""

import asyncio
import os
import subprocess
from pathlib import Path

from anka.agent import properties
from anka.agent.properties import FAILS, HOLDS, NOT_CHECKABLE, PROVES_NOTHING, TIMED_OUT
from anka.agent.specs import Spec


def make_spec(tmp_path: Path, code: str, name: str = "adults") -> Spec:
    """A project with one module, and a spec whose design names that module."""
    module = "adult.py" if "is_adult" in code else "sums.py"
    root = tmp_path / "project"
    (root / "specs" / name).mkdir(parents=True)
    (root / module).write_text(code, encoding="utf-8")
    (root / "specs" / name / "requirements.md").write_text(
        "# Requirements Document\n\n## Introduction\nAdults.\n\n## Requirements\n\n"
        "### Requirement 1: Adults\n\n**User Story:** As a user, I want adults, so that I can join.\n\n"
        "#### Acceptance Criteria\n\n1. WHEN the age is 18 or more THE SYSTEM SHALL accept it\n\n"
        "## Assumptions\nNone.\n",
        encoding="utf-8",
    )
    (root / "specs" / name / "design.md").write_text(
        f"# Design Document\n\n## Files to Touch\n- {module}: the check\n", encoding="utf-8"
    )
    return Spec(name, root, root / "specs" / name)


ADULT = "def is_adult(age):\n    return age >= 18\n"
SUMS = "def total(xs):\n    return sum(xs) + (1 if len(xs) > 2 else 0)\n"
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


def fenced(code: str) -> str:
    return f"Here is the test:\n```python\n{code}```\n"


def scripted(*answers):
    """A model that answers in turn; it keeps every question it was asked."""
    asked = []

    async def ask(system, text):
        asked.append(text)
        return answers[len(asked) - 1]

    ask.asked = asked
    return ask


def local_run(argv, cwd, env):
    """Run pytest for real, without the sandbox; the tests of the sandbox are elsewhere."""
    try:
        done = subprocess.run(
            argv,
            cwd=cwd,
            env={**os.environ, **env},
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        return None, ""
    return done.returncode, done.stdout + done.stderr


def check(spec, ask, run=local_run):
    return asyncio.run(properties.check(spec, ask, run))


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
    [outcome] = check(spec, ask)
    assert outcome.verdict == HOLDS
    assert outcome.caught >= 1 and outcome.tried >= outcome.caught
    assert len(ask.asked) == 1
    # The test is kept beside the spec, next to the results.
    assert (spec.folder / "properties" / "test_requirement_1.py").read_text().startswith("from")
    assert properties.stored(spec)[0]["verdict"] == HOLDS


def test_a_failing_input_is_made_smaller_and_named(tmp_path):
    spec = make_spec(tmp_path, SUMS)
    [outcome] = check(spec, scripted(fenced(SUM_TEST)))
    assert outcome.verdict == FAILS
    # Three is the smallest list the bug needs, and each number is made as small as it can be.
    assert outcome.input == "[0, 0, 0]"
    assert properties.stored(spec)[0]["input"] == "[0, 0, 0]"


def test_a_property_that_proves_nothing_is_written_once_more(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    ask = scripted(fenced(WEAK), fenced(STRONG))
    [outcome] = check(spec, ask)
    assert outcome.verdict == HOLDS
    assert len(ask.asked) == 2
    assert "proves nothing" in ask.asked[1]
    assert "adult.py" in ask.asked[1]


def test_a_property_that_still_proves_nothing_is_not_called_holds(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    [outcome] = check(spec, scripted(fenced(WEAK), fenced(WEAK)))
    assert outcome.verdict == PROVES_NOTHING
    assert outcome.verdict != HOLDS


def test_a_requirement_that_cannot_be_checked_says_why(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    answer = "NOT CHECKABLE: it is about how the form looks"
    [outcome] = check(spec, scripted(answer))
    assert outcome.verdict == NOT_CHECKABLE
    assert "looks" in outcome.why


def test_a_run_that_times_out_is_not_holds(tmp_path):
    spec = make_spec(tmp_path, ADULT)

    def slow(argv, cwd, env):
        return None, ""

    [outcome] = check(spec, scripted(fenced(STRONG)), slow)
    assert outcome.verdict == TIMED_OUT
    assert outcome.verdict != HOLDS


def test_a_test_that_errors_is_not_taken_for_a_failure(tmp_path):
    spec = make_spec(tmp_path, ADULT)
    broken = "from anka_property import forall\nfrom adult import nothing_here\n\n\ndef test_requirement_1():\n    forall(None, None)\n"
    [outcome] = check(spec, scripted(fenced(broken)))
    assert outcome.verdict == NOT_CHECKABLE
    assert outcome.input == ""


def test_the_listing_and_the_desktop_show_the_last_check(tmp_path):
    from anka.cli.specs import checks_summary, progress
    from anka.screen.data import _properties

    spec = make_spec(tmp_path, ADULT)
    spec.path("tasks.md").write_text("- [ ] 1. Add it\n", encoding="utf-8")
    assert checks_summary(spec) == ""
    check(spec, scripted(fenced(STRONG)))
    assert "holds" in progress(spec)
    [item] = _properties(spec)
    assert (item["number"], item["verdict"], item["input"]) == ("1", HOLDS, "")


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
