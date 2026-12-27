# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Parts: the plan's form, its needs, and the state that survives a restart."""

import json
import os
import subprocess
import sys

import pytest

from anka.agent import parts as plans
from anka.agent.parts import PartsError


def plan_text(*items):
    return json.dumps({"parts": list(items)})


def item(title="t", files=("a.py",), needs=()):
    return {"title": title, "task": "Do " + title + ".", "files": list(files), "needs": list(needs)}


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    return tmp_path


def error_key(text):
    """The refusal as it reads, with its numbers filled in."""
    with pytest.raises(PartsError) as found:
        plans.parse_plan(text)
    return found.value.key.format(**found.value.values)


def test_a_plan_of_two_parts_is_read_with_its_files_and_needs():
    parts = plans.parse_plan(plan_text(item("one", ["src/a.py"]), item("two", ["tests/"], [1])))
    assert [part.title for part in parts] == ["one", "two"]
    assert parts[0].files == ("src/a.py",)
    assert parts[1].needs == (1,)


def test_the_answer_may_carry_words_around_the_json():
    text = "Here is the split:\n" + plan_text(item("one"), item("two")) + "\nThanks."
    assert len(plans.parse_plan(text)) == 2


def test_a_plan_with_more_than_six_parts_or_none_is_refused():
    assert "from 1 to 6" in error_key(plan_text(*[item(str(n), [f"f{n}.py"]) for n in range(7)]))
    assert "from 1 to 6" in error_key(plan_text())


@pytest.mark.parametrize(
    "bad",
    [
        {"title": "", "task": "x", "files": []},
        {"title": "x", "task": "  ", "files": []},
        {"title": "x", "task": "y", "files": ["/etc/passwd"]},
        {"title": "x", "task": "y", "files": ["../outside.py"]},
        {"title": "x", "task": "y", "files": ["C:/elsewhere.py"]},
        {"title": "x", "task": "y", "files": ["~/notes.txt"]},
        {"title": "x", "task": "y", "files": [3]},
        {"title": "x", "task": "y", "needs": "1"},
        {"title": "x", "task": "y", "needs": [True]},
        {"title": "x", "task": "y", "needs": [9]},
    ],
)
def test_a_bad_part_is_refused_in_plain_words(bad):
    key = error_key(json.dumps({"parts": [item("ok"), bad]}))
    assert key.startswith("Part 2") or key.startswith("The needs of part 2"), key


def test_not_json_is_refused():
    assert error_key("I would split it in two.") == (
        "The plan is not a JSON object with a list of parts"
    )


def test_parts_that_need_each_other_are_refused():
    text = plan_text(item("a", needs=[2]), item("b", needs=[1]))
    assert "need each other" in error_key(text)


def test_parts_naming_the_same_file_are_put_one_after_the_other():
    parts = plans.serialize(plans.parse_plan(plan_text(item("a", ["x.py"]), item("b", ["x.py"]))))
    assert parts[1].needs == (1,)


def test_parts_in_different_folders_stay_side_by_side():
    parts = plans.serialize(
        plans.parse_plan(plan_text(item("a", ["src/x.py"]), item("b", ["docs/readme.md"])))
    )
    assert parts[0].needs == () and parts[1].needs == ()


def test_a_folder_and_a_file_inside_it_count_as_the_same_place():
    parts = plans.serialize(
        plans.parse_plan(plan_text(item("a", ["src/"]), item("b", ["src/x.py"])))
    )
    assert parts[1].needs == (1,)


def test_a_part_that_names_no_file_is_kept_apart_from_the_others():
    parts = plans.serialize(plans.parse_plan(plan_text(item("a", []), item("b", ["x.py"]))))
    assert parts[1].needs == (1,)


def test_a_need_that_already_orders_two_parts_is_not_added_twice():
    text = plan_text(item("a", ["x.py"]), item("b", ["y.py"], [1]), item("c", ["x.py"], [2]))
    parts = plans.serialize(plans.parse_plan(text))
    assert parts[2].needs == (2,)


def test_ready_waits_for_needs_and_blocked_names_the_parts_of_a_failure(config):
    parts = plans.serialize(
        plans.parse_plan(
            plan_text(item("a", ["x.py"]), item("b", ["y.py"]), item("c", ["z.py"], [1]))
        )
    )
    plan = plans.make_plan("goal", parts, budget=1.0, now=1.0)
    assert [part.number for part in plan.ready()] == [1, 2]
    plan.part(1).state = plans.FAILED
    assert plan.blocked() == {3}
    assert [part.number for part in plan.ready()] == [2]
    plan.part(1).state = plans.DONE
    assert [part.number for part in plan.ready()] == [2, 3]


def test_state_survives_a_restart_and_a_part_whose_process_ended_is_failed(config):
    root = config / "project"
    root.mkdir()
    parts = plans.serialize(plans.parse_plan(plan_text(item("a", ["x.py"]), item("b", ["y.py"]))))
    plan = plans.make_plan("goal", parts, budget=2.0, now=5.0)
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    plan.part(1).state, plan.part(1).pid = plans.WORKING, dead.pid
    plan.part(2).state, plan.part(2).pid = plans.WORKING, os.getpid()
    plans.save(root, plan)
    again = plans.load(root)
    assert again.goal == "goal" and again.budget == 2.0
    assert again.part(1).state == plans.FAILED
    assert again.part(1).reason == "stopped before it finished"
    assert again.part(2).state == plans.WORKING  # This process still works on it.


def test_a_broken_state_file_is_no_plan(config):
    root = config / "project"
    root.mkdir()
    plans.state_file(root).parent.mkdir(parents=True)
    plans.state_file(root).write_text("{not json", encoding="utf-8")
    assert plans.load(root) is None
