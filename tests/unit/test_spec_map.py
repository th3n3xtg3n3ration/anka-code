# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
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
        assert set(item) == {
            "n",
            "text",
            "state",
            "why",
            "tasks",
            "files",
            "tests",
            "check",
            "criteria",
        }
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


def finish(spec, number, **facts):
    """Finish a task the way a run does: its box is ticked, and its record is kept."""
    plan = spec.plan()
    specs.record_task(spec, plan.tasks[number], True, **facts)
    specs.settle(spec, plan.states(), number)


def test_a_finished_task_is_recorded_beside_the_spec(tmp_path):
    spec = make(tmp_path)
    finish(spec, "1", files=["adder.py"], added=1, removed=1, tests=["pytest -q"])
    assert spec.path(specs.STATE).is_file()
    map_ = specs.spec_map(tmp_path, spec)
    task = map_["tasks"][0]
    assert (task["files"], task["tests"], task["added"], task["removed"]) == (
        ["adder.py"],
        ["pytest -q"],
        1,
        1,
    )
    assert task["state"] == "done"


def test_a_check_is_not_the_only_way_to_proof(tmp_path):
    spec = make(tmp_path)
    finish(spec, "1", tests=["pytest -q"], proof={"tests_prove_change": True})
    requirement = specs.spec_map(tmp_path, spec)["requirements"][0]
    assert requirement["state"] == "open"  # Task 2 still waits for requirement 1.
    finish(spec, "2", tests=["pytest -q"], proof={"tests_prove_change": True})
    requirement = specs.spec_map(tmp_path, spec)["requirements"][0]
    assert requirement["state"] == "proved"
    assert requirement["files"] == [] and requirement["tests"] == ["pytest -q"]


def test_a_task_finished_without_proof_is_only_done(tmp_path):
    spec = make(tmp_path)
    finish(spec, "1", tests=["pytest -q"], proof={"tests_prove_change": None})
    finish(spec, "2", tests=["pytest -q"], proof={"tests_prove_change": None})
    requirement = specs.spec_map(tmp_path, spec)["requirements"][0]
    assert requirement["state"] == "done"


def test_a_failed_try_marks_its_task_as_failed(tmp_path):
    spec = make(tmp_path)
    specs.record_task(spec, spec.plan().tasks["2"], False)
    states = {item["n"]: item["state"] for item in specs.spec_map(tmp_path, spec)["tasks"]}
    assert states["2"] == "fails"


def test_a_record_keeps_no_secret(tmp_path):
    spec = make(tmp_path)
    finish(spec, "1", tests=["API_KEY=sk-live-abc123xyz pytest"])
    text = spec.path(specs.STATE).read_text(encoding="utf-8")
    assert "abc123xyz" not in text
    assert "[redacted]" in text


def test_a_changed_requirement_marks_the_tasks_finished_with_the_old_text(tmp_path):
    spec = make(tmp_path)
    finish(spec, "1", tests=["pytest -q"])
    text = REQUIREMENTS.replace("return their sum", "return their total")
    spec.path(specs.REQUIREMENTS).write_text(text, encoding="utf-8")
    map_ = specs.spec_map(tmp_path, spec)
    assert {item["n"]: item["state"] for item in map_["tasks"]}["1"] == "changed"
    first = map_["requirements"][0]
    assert first["state"] == "changed"
    assert "1 tasks" in first["why"] or "1 task" in first["why"]
    assert map_["requirements"][1]["state"] == "open"


def test_a_spec_without_records_is_read_as_before(tmp_path):
    spec = make(tmp_path)
    assert not spec.path(specs.STATE).exists()
    map_ = specs.spec_map(tmp_path, spec)
    assert [item["state"] for item in map_["tasks"]] == ["done", "open", "open"]


def reword(spec, old, new):
    text = spec.read(specs.REQUIREMENTS).replace(old, new)
    spec.path(specs.REQUIREMENTS).write_text(text, encoding="utf-8")


def test_a_change_of_requirement_one_moves_its_tasks_and_what_needs_them(tmp_path):
    spec = make(tmp_path)
    finish(spec, "1", tests=["pytest -q"])
    finish(spec, "2", tests=["pytest -q"])
    finish(spec, "3", tests=["pytest -q"])
    reword(spec, "return their sum", "return their total")
    map_ = specs.spec_map(tmp_path, spec)
    states = {item["n"]: item["state"] for item in map_["tasks"]}
    # Task 3 follows task 2 in the file, so it rests on the old text too.
    assert states == {"1": "changed", "2": "changed", "3": "changed"}
    first, second = map_["requirements"]
    assert first["state"] == "changed" and "2 tasks" in first["why"]
    assert second["state"] == "changed" and "depends" in second["why"]


def test_a_change_of_requirement_two_leaves_requirement_one_alone(tmp_path):
    spec = make(tmp_path)
    finish(spec, "1", tests=["pytest -q"])
    finish(spec, "2", tests=["pytest -q"])
    finish(spec, "3", tests=["pytest -q"])
    reword(spec, "SHALL show it", "SHALL show it twice")
    map_ = specs.spec_map(tmp_path, spec)
    assert [item["state"] for item in map_["requirements"]] == ["done", "changed"]
    assert {item["n"]: item["state"] for item in map_["tasks"]}["2"] == "done"


def test_the_redo_list_names_the_tasks_and_the_wording_before_and_after(tmp_path):
    spec = make(tmp_path)
    finish(spec, "1", tests=["pytest -q"])
    finish(spec, "2", tests=["pytest -q"])
    finish(spec, "3", tests=["pytest -q"])
    assert specs.redo_list(spec) == ([], [])
    reword(spec, "return their sum", "return their total")
    tasks, changes = specs.redo_list(spec)
    assert [task.number for task in tasks] == ["1", "2", "3"]
    assert [item["n"] for item in changes] == ["1"]
    assert "return their sum" in changes[0]["said"]
    assert "return their total" in changes[0]["says"]
    request = specs.update_request(spec, tasks[0], changes)
    assert "It said:" in request and "It says now:" in request
    assert "return their total" in request and request.endswith(specs.task_request(spec, tasks[0]))


def test_a_task_that_only_depends_on_a_change_is_asked_to_check_its_fit(tmp_path):
    spec = make(tmp_path)
    finish(spec, "1", tests=["pytest -q"])
    finish(spec, "2", tests=["pytest -q"])
    finish(spec, "3", tests=["pytest -q"])
    reword(spec, "return their sum", "return their total")
    tasks, changes = specs.redo_list(spec)
    # Task 3 serves requirement 2, whose words did not change; it follows task 2 in the file.
    assert [task.number for task in tasks] == ["1", "2", "3"]
    request = specs.update_request(spec, tasks[2], changes)
    assert "A task that this one needs" in request
    assert "It said:" not in request


def test_needs_lines_are_read(tmp_path):
    plan = specs.parse_tasks(
        "- [ ] 1. a\n  - needs: none\n- [ ] 2. b\n  - needs: 1, 1.1\n- [ ] 3. c\n"
    )
    assert plan.tasks["1"].needs == ()
    assert plan.tasks["2"].needs == ("1", "1.1")
    assert plan.tasks["3"].needs is None


def test_tasks_that_need_nothing_from_each_other_share_a_wave(tmp_path):
    plan = """\
# Implementation Plan

- [ ] 1. Add the function
  - needs: none
- [ ] 2. Show the sum
  - needs: none
- [ ] 3. Refuse text
  - needs: 1, 2
"""
    map_ = specs.spec_map(tmp_path, make(tmp_path, plan=plan))
    assert map_["waves"] == [["1", "2"], ["3"]]
    assert {item["n"]: item["needs"] for item in map_["tasks"]}["3"] == ["1", "2"]


def test_the_next_task_is_one_whose_needs_are_done(tmp_path):
    plan = """\
- [ ] 1. First, after two
  - needs: 2
- [ ] 2. Second
  - needs: none
"""
    found = make(tmp_path, plan=plan).plan()
    assert found.pick().number == "2"
    with pytest.raises(SpecError, match="needs other tasks first"):
        found.pick("1")


def test_gaps_are_read_from_a_model_answer_and_bad_ones_are_left_out():
    answer = """Here:
```json
[{"requirement": "1", "kind": "unclear", "text": "THE SYSTEM SHALL say what 'fast' means"},
 {"requirement": null, "kind": "missing", "text": "IF the input is empty THEN THE SYSTEM SHALL refuse it"},
 {"requirement": "x", "kind": "unclear", "text": "bad number"},
 {"requirement": "2", "kind": "invented", "text": "bad kind"},
 {"requirement": "2", "kind": "contradiction", "text": ""},
 "not an object"]
```"""
    gaps = specs.parse_gaps(answer)
    assert gaps == [
        {"requirement": "1", "kind": "unclear", "text": "THE SYSTEM SHALL say what 'fast' means"},
        {
            "requirement": None,
            "kind": "missing",
            "text": "IF the input is empty THEN THE SYSTEM SHALL refuse it",
        },
    ]
    assert specs.parse_gaps("no list here") == []
    assert specs.parse_gaps("[not json]") == []
    assert specs.parse_gaps("[]") == []


def test_gaps_are_shown_only_for_the_text_they_were_found_in(tmp_path):
    spec = make(tmp_path)
    gaps = [{"requirement": "1", "kind": "unclear", "text": "say what fast means"}]
    specs.save_gaps(spec, gaps)
    [shown] = specs.spec_map(tmp_path, spec)["gaps"]
    assert {k: v for k, v in shown.items() if k != "key"} == gaps[0]
    assert shown["key"] == specs.gap_key(gaps[0])
    reword(spec, "return their sum", "return their total")
    assert specs.spec_map(tmp_path, spec)["gaps"] == []
    assert specs.CHECK_TEXT_REQUEST in specs.check_text_request(spec)


def test_a_comment_is_kept_on_its_line_until_a_change_answers_it(tmp_path):
    spec = make(tmp_path)
    comment = specs.add_comment(spec, "requirements.md", 3, "  say what fast means  ")
    assert comment["state"] == "open" and comment["body"] == "say what fast means"
    assert comment["text"] == "## Introduction"
    assert specs.open_comments(spec) == [comment]
    assert specs.spec_map(tmp_path, spec)["comments"][0]["id"] == comment["id"]
    specs.mark_comments(spec, [comment["id"]], "answered")
    assert specs.open_comments(spec) == []
    assert specs.spec_map(tmp_path, spec)["comments"][0]["state"] == "answered"


def test_a_comment_needs_a_spec_file_a_real_line_and_words(tmp_path):
    spec = make(tmp_path)
    with pytest.raises(SpecError, match="not on"):
        specs.add_comment(spec, "design.py", 1, "x")
    with pytest.raises(SpecError, match="has no line"):
        specs.add_comment(spec, "tasks.md", 999, "x")
    with pytest.raises(SpecError, match="needs words"):
        specs.add_comment(spec, "tasks.md", 1, "   ")


def test_comments_on_one_file_are_sent_together_as_a_change_of_that_file(tmp_path):
    spec = make(tmp_path)
    first = specs.add_comment(spec, "tasks.md", 1, "split this")
    second = specs.add_comment(spec, "tasks.md", 3, "name the file")
    request = specs.comments_request(spec, "tasks.md", [first, second])
    assert "Change specs/adder/tasks.md" in request and "Change only that file" in request
    assert "split this" in request and "name the file" in request
    assert "(the line says: - [x] 1. Add the function)" in request


def test_a_running_mark_counts_only_while_its_process_lives(tmp_path):
    import subprocess
    import sys

    from anka.kernel.store import owner_name

    spec = make(tmp_path)
    task = spec.plan().tasks["1"]
    specs.mark_running(spec, task)
    assert spec_map_state(tmp_path, spec, "1") == "working"
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    state = specs.load_state(spec)
    state["tasks"]["1"]["running"] = owner_name(gone.pid)
    specs._write_state(spec, state)
    assert spec_map_state(tmp_path, spec, "1") != "working"  # The process has died: not working.
    specs.mark_running(spec, task)
    specs.clear_running(spec, "1")
    assert "running" not in specs.load_state(spec)["tasks"]["1"]
    assert spec_map_state(tmp_path, spec, "1") != "working"


def spec_map_state(root, spec, number):
    return next(item for item in specs.spec_map(root, spec)["tasks"] if item["n"] == number)[
        "state"
    ]


def test_a_gap_left_stays_left_for_this_text_of_the_requirements(tmp_path):
    spec = make(tmp_path)
    specs.save_gaps(spec, [{"requirement": "1", "kind": "unclear", "text": "say what fast means"}])
    [gap] = specs.spec_map(tmp_path, spec)["gaps"]
    specs.leave_gap(spec, gap["key"])
    assert specs.spec_map(tmp_path, spec)["gaps"] == []
    specs.save_gaps(spec, [{"requirement": "1", "kind": "unclear", "text": "say what fast means"}])
    assert specs.spec_map(tmp_path, spec)["gaps"] == []  # Found again, and still left.
    with pytest.raises(SpecError):
        specs.leave_gap(spec, "000000000000")


def test_a_finished_requirement_without_a_named_test_says_so(tmp_path):
    spec = make(tmp_path, plan=PLAN.replace("- [ ] 2.", "- [x] 2."))
    specs.record_task(spec, spec.plan().tasks["1"], True, files=["a.py"], tests=[])
    specs.record_task(spec, spec.plan().tasks["2"], True, files=["a.py"], tests=[])
    requirement = specs.spec_map(tmp_path, spec)["requirements"][0]
    assert requirement["state"] == "done"
    assert requirement["why"] == "Its tasks are finished; no test is named for it"


def test_a_change_of_the_record_waits_for_the_change_before_it(tmp_path):
    # The window, the console and `anka spec run` share state.json: one read-change-write at a time.
    import threading

    spec = make(tmp_path)
    holder = specs._state_lock(spec)
    holder.__enter__()
    done = threading.Event()

    def comment():
        specs.add_comment(spec, "requirements.md", 3, "say what fast means")
        done.set()

    thread = threading.Thread(target=comment)
    thread.start()
    try:
        assert not done.wait(0.3)  # Another change holds the record: this one waits.
    finally:
        holder.__exit__(None, None, None)
    thread.join(5)
    assert done.is_set()
    assert len(specs.open_comments(spec)) == 1


def test_a_gap_stays_while_the_wording_of_its_own_requirement_does(tmp_path):
    spec = make(tmp_path)
    specs.save_gaps(
        spec,
        [
            {"requirement": "1", "kind": "unclear", "text": "say what fast means"},
            {"requirement": "2", "kind": "missing", "text": "say what happens with zero"},
        ],
    )
    reword(spec, "return their sum", "return their total")  # Only requirement 1 changed.
    assert [gap["requirement"] for gap in specs.spec_map(tmp_path, spec)["gaps"]] == ["2"]


def test_a_missing_case_is_added_as_the_next_criterion_and_the_story_stays():
    document = specs.add_criterion(REQUIREMENTS, "1", "IF the sum overflows THEN refuse it")
    lines = document.splitlines()
    assert "**User Story:** As a user, I want sums, so that I can count." in lines
    index = lines.index("2. IF a value is not a number THEN THE SYSTEM SHALL refuse it")
    assert lines[index + 1] == "3. IF the sum overflows THEN refuse it"
    assert lines[index + 2] == ""  # The next requirement is not touched.
    assert "### Requirement 2: Showing" in lines


def test_a_requirement_without_criteria_gets_a_list_with_the_case_in_the_file_s_line_ends(tmp_path):
    without = REQUIREMENTS.replace(
        "#### Acceptance Criteria\n\n1. WHEN the sum is known THE SYSTEM SHALL show it\n", ""
    )
    crlf = without.replace("\n", "\r\n")
    document = specs.add_criterion(crlf, "2", "WHEN the sum is zero THE SYSTEM SHALL show 0")
    assert (
        "#### Acceptance Criteria\r\n\r\n1. WHEN the sum is zero THE SYSTEM SHALL show 0\r\n"
        in document
    )
    assert document.count("\r\n") == document.count("\n")  # No line of the file lost its end.


def test_a_criterion_is_worded_again_under_its_number_and_the_map_lists_it(tmp_path):
    document = specs.set_criterion(
        REQUIREMENTS, "1.2", "IF a value is text THEN THE SYSTEM SHALL refuse it"
    )
    assert "2. IF a value is text THEN THE SYSTEM SHALL refuse it\n" in document
    assert specs.set_criterion(REQUIREMENTS, "1.9", "x") is None
    spec = make(tmp_path)
    [first] = [item for item in specs.spec_map(tmp_path, spec)["requirements"] if item["n"] == "1"]
    assert first["criteria"] == [
        {"n": "1.1", "text": "WHEN two numbers are given THE SYSTEM SHALL return their sum"},
        {"n": "1.2", "text": "IF a value is not a number THEN THE SYSTEM SHALL refuse it"},
    ]


def test_the_story_is_the_only_line_a_sentence_changes(tmp_path):
    document = specs.set_sentence(
        REQUIREMENTS, "2", "As a user, I want the total, so that I can read it."
    )
    assert "**User Story:** As a user, I want the total, so that I can read it.\n" in document
    assert "1. WHEN the sum is known THE SYSTEM SHALL show it" in document


def test_a_gap_for_a_requirement_still_applies_after_a_criterion_is_added_to_it(tmp_path):
    spec = make(tmp_path)
    specs.save_gaps(spec, [{"requirement": "2", "kind": "missing", "text": "say what zero shows"}])
    before = spec.read("requirements.md")
    after = specs.add_criterion(before, "2", "WHEN the sum is zero THE SYSTEM SHALL show 0")
    spec.path("requirements.md").write_text(after, encoding="utf-8")
    specs.carry_gaps(spec, before, after, "2")
    assert [gap["text"] for gap in specs.spec_map(tmp_path, spec)["gaps"]] == [
        "say what zero shows"
    ]
