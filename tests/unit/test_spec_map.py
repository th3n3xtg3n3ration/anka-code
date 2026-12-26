"""The spec as one map: requirements with their tasks and states, tasks in waves."""

import json

import pytest

from anka.agent import properties, specs
from anka.agent.specs import SpecError

REQUIREMENTS = """\
# Requirements Document

## Introduction
Sums for a calculator.

## Requirements

### Requirement 1: Adding

**User Story:** As a user, I want sums, so that I can count.

#### Acceptance Criteria

1. WHEN two numbers are given THE SYSTEM SHALL return their sum
2. IF a value is not a number THEN THE SYSTEM SHALL refuse it

### Requirement 2: Showing

**User Story:** As a user, I want to see the sum, so that I can read it.

#### Acceptance Criteria

1. WHEN the sum is known THE SYSTEM SHALL show it
"""
PLAN = """\
# Implementation Plan

- [x] 1. Add the function
  - _Requirements: 1.1_
- [ ] 2. Refuse text
  - _Requirements: 1.2_
- [ ] 3. Show the sum
  - _Requirements: 2.1_
"""


def make(root, plan=PLAN, requirements=REQUIREMENTS):
    path = root / specs.FOLDER / "adder"
    path.mkdir(parents=True)
    (path / "requirements.md").write_text(requirements, encoding="utf-8")
    (path / "design.md").write_text("# Design\n\nadder.py\n", encoding="utf-8")
    (path / "tasks.md").write_text(plan, encoding="utf-8")
    (root / "adder.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    return specs.find_spec(root, "adder")


def store_check(spec, verdict, number="1", input_text=""):
    """Write properties.json as a check of the current text would have left it."""
    requirements_sha, code = properties._fingerprint(spec)
    row = {"number": number, "verdict": verdict, "input": input_text}
    data = {
        "checked_at": "2026-12-26T10:00:00+00:00",
        "requirements": requirements_sha,
        "code": code,
        "spent": 0.0,
        "results": [row],
    }
    spec.path(properties.STORED).write_text(json.dumps(data), encoding="utf-8")


def test_requirements_show_their_tasks_and_states(tmp_path):
    spec = make(tmp_path)
    map_ = specs.spec_map(tmp_path, spec)
    by_number = {item["n"]: item for item in map_["requirements"]}
    assert [item["n"] for item in map_["requirements"]] == ["1", "2"]
    assert by_number["1"]["text"] == "As a user, I want sums, so that I can count."
    assert by_number["1"]["tasks"] == ["1", "2"]
    assert by_number["1"]["state"] == "open"
    assert by_number["2"]["tasks"] == ["3"]
    assert by_number["2"]["state"] == "open"
    states = {item["n"]: item["state"] for item in map_["tasks"]}
    assert states == {"1": "done", "2": "open", "3": "open"}


def test_a_requirement_whose_tasks_are_all_finished_is_done(tmp_path):
    plan = PLAN.replace("- [ ] 2.", "- [x] 2.").replace("- [ ] 3.", "- [x] 3.")
    map_ = specs.spec_map(tmp_path, make(tmp_path, plan=plan))
    assert [item["state"] for item in map_["requirements"]] == ["done", "done"]
    assert map_["requirements"][0]["why"]


def test_a_check_that_holds_on_the_current_text_proves_the_requirement(tmp_path):
    spec = make(tmp_path)
    store_check(spec, "holds")
    requirement = specs.spec_map(tmp_path, spec)["requirements"][0]
    assert requirement["state"] == "proved"
    assert requirement["check"] == {"result": "holds", "input": ""}


def test_a_failing_check_names_the_input(tmp_path):
    spec = make(tmp_path)
    store_check(spec, "fails", input_text="[0, -1]")
    requirement = specs.spec_map(tmp_path, spec)["requirements"][0]
    assert requirement["state"] == "fails"
    assert requirement["check"]["input"] == "[0, -1]"


def test_a_check_of_older_code_is_not_used(tmp_path):
    spec = make(tmp_path)
    store_check(spec, "holds")
    (tmp_path / "adder.py").write_text("def add(a, b):\n    return a\n", encoding="utf-8")
    requirement = specs.spec_map(tmp_path, spec)["requirements"][0]
    assert requirement["check"] is None
    assert requirement["state"] == "open"


def test_tasks_without_needs_follow_the_order_of_the_file(tmp_path):
    spec = make(tmp_path)
    waves = specs.spec_map(tmp_path, spec)["waves"]
    assert waves == [["1"], ["2"], ["3"]]


def test_the_map_is_plain_data(tmp_path):
    map_ = specs.spec_map(tmp_path, make(tmp_path))
    assert set(map_) == {"requirements", "tasks", "waves", "gaps", "comments"}
    assert json.loads(json.dumps(map_)) == map_
    assert map_["gaps"] == [] and map_["comments"] == []
    for item in map_["requirements"]:
        assert set(item) == {"n", "text", "state", "why", "tasks", "files", "tests", "check"}
    for item in map_["tasks"]:
        assert item["state"] in specs.TASK_STATES
        assert set(item) >= {"n", "text", "requirement", "needs", "wave", "state", "files"}


def test_a_spec_of_another_root_is_refused(tmp_path):
    spec = make(tmp_path)
    with pytest.raises(SpecError):
        specs.spec_map(tmp_path / "elsewhere", spec)


def test_a_spec_without_a_requirement_heading_has_no_requirements(tmp_path):
    spec = make(tmp_path, requirements="# Nothing here\n")
    map_ = specs.spec_map(tmp_path, spec)
    assert map_["requirements"] == []
    assert [item["n"] for item in map_["tasks"]] == ["1", "2", "3"]
