# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Steps that wait for a yes: the "[ask]" mark, "ask me before step N", and a yes sentence that starts them."""

import asyncio

from rich.console import Console

from anka.agent import asks, specs, stages
from anka.cli.specs import run_unattended
from tests.unit.test_specs import make_spec

MARKED_TASKS = "# Tasks\n\n- [ ] 1. First [ask]\n- [ ] 2. Second\n"
STAGES = "# P\n\n## 1. A\nAim: a\nProves: true\n\n## 2. B [ask]\nAim: b\nProves: true\n"


def test_the_mark_is_read_from_a_title_and_taken_off_it():
    assert asks.split_mark("Build the adder [ask]") == ("Build the adder", True)
    assert asks.split_mark("Build the adder [ASK]  ") == ("Build the adder", True)
    assert asks.split_mark("Build the adder") == ("Build the adder", False)


def test_sentences_name_the_step_in_english_and_turkish():
    assert asks.before_numbers("ask me before step 3") == ["3"]
    assert asks.before_numbers("3. adımdan önce bana sor") == ["3"]
    assert asks.before_numbers("ask me before task 2.1") == ["2.1"]
    assert asks.before_numbers("ask me before step 3 " + "x" * 300) == []


def test_a_yes_sentence_is_yes_and_a_request_is_not():
    assert asks.is_yes("yes, go on")
    assert asks.is_yes("evet, devam et")
    assert asks.is_yes("tamam")
    assert not asks.is_yes("change the total function")


def test_a_parked_step_is_started_by_a_yes_sentence_with_its_number(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    root = tmp_path / "project"
    root.mkdir()
    asks.park(root, "stage:2")
    assert asks.answer(root, "change the total function") is None
    assert asks.answer(root, "yes, but step 3 first") is None  # The sentence names another step.
    assert asks.answer(root, "evet, 2. adımı yap") == "stage:2"
    assert asks.waiting(root) is None
    assert not asks.wants_yes(root, "stage:2", "2", True)  # Allowed for this run.


def test_a_before_sentence_asks_for_that_number_only(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    root = tmp_path / "project"
    root.mkdir()
    asks.mark_before(root, ["3"])
    assert asks.wants_yes(root, "stage:3", "3", False)
    assert not asks.wants_yes(root, "stage:2", "2", False)


def test_a_stage_heading_with_the_mark_is_parsed_as_asking():
    found = stages.parse(STAGES)
    assert [(stage.title, stage.ask) for stage in found] == [("1. A", False), ("2. B", True)]


def test_a_gate_that_says_no_stops_the_stages_at_that_stage():
    found = stages.parse(STAGES)
    ran = []

    async def go(index, request):
        ran.append(index)
        return True

    async def gate(index, stage):
        return not stage.ask

    async def no_new_conversation():
        return None

    state = stages.State(plan_hash="x")
    passed = asyncio.run(
        stages.run(
            found,
            state,
            lambda st: None,
            no_new_conversation,
            lambda: [],
            lambda: "",
            go,
            gate,
        )
    )
    assert passed is False and ran == [0] and state.current == 1


def test_an_unattended_task_with_the_mark_waits_and_is_not_run(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    spec = make_spec(tmp_path, plan=MARKED_TASKS)

    def no_executor():
        raise AssertionError("a task that waits for a yes must not start")

    console = Console(file=open(tmp_path / "out.txt", "w"), width=120)
    ok = asyncio.run(run_unattended(spec, console, no_executor, number="1", budget_usd=5.0))
    assert ok is False
    assert asks.waiting(spec.root) == f"task:{spec.name}:1"
    assert "waits for your yes" in (tmp_path / "out.txt").read_text(encoding="utf-8")


def test_spec_tasks_read_the_mark():
    plan = specs.parse_tasks(MARKED_TASKS)
    assert plan.tasks["1"].ask and plan.tasks["1"].title == "First"
    assert not plan.tasks["2"].ask and plan.tasks["2"].title == "Second"
