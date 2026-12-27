# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A step marked "ask: true" waits for the user's yes: its agent never starts before it."""

import asyncio

import pytest

from anka.agent import recipes
from anka.agent.recipes import Outcome, RecipeError, Runner

ASKING = "description: Check a change\ninputs: [input]\n\n## 1. Ask first\nask: true\n\nDo it to {input}.\n"
PLAIN = "description: Check a change\ninputs: [input]\n\n## 1. Do it\n\nDo it to {input}.\n"


def runner_that_must_not_run(calls):
    async def do(request, agent, budget, check):
        calls.append(request)
        return Outcome(ok=True, cost=0.0)

    async def check(command):
        return True, ""

    return Runner(do=do, check=check)


def test_ask_true_and_false_are_read_and_anything_else_is_refused():
    assert recipes.parse(ASKING, "r").steps[0].ask is True
    assert recipes.parse(PLAIN, "r").steps[0].ask is False
    with pytest.raises(RecipeError):
        recipes.parse(ASKING.replace("ask: true", "ask: maybe"), "r")


def test_a_run_stops_before_an_asking_step_and_runs_nothing_of_it(tmp_path):
    recipe = recipes.parse(ASKING, "r")
    progress = recipes.new_progress(recipe, {"input": "x"})
    calls = []
    report = asyncio.run(
        recipes.run(recipe, progress, runner_that_must_not_run(calls), 1.0, lambda p: None)
    )
    assert calls == [] and not report.finished
    assert report.stop.reason == "waits for your yes" and progress.done == {}


def test_the_yes_lets_the_step_run_and_it_is_kept_with_the_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    recipe = recipes.parse(ASKING, "r")
    progress = recipes.new_progress(recipe, {"input": "x"})
    progress.allowed.append("1")
    calls = []
    report = asyncio.run(
        recipes.run(recipe, progress, runner_that_must_not_run(calls), 1.0, lambda p: None)
    )
    assert calls and report.finished
    recipes.save_progress(tmp_path, progress)
    loaded = recipes.load_progress(tmp_path, "r")
    # The state-file yes was used by this run and is gone after it.
    assert loaded is not None and loaded.allowed == []


def test_a_recipe_without_ask_is_not_stopped(tmp_path):
    recipe = recipes.parse(PLAIN, "r")
    progress = recipes.new_progress(recipe, {"input": "x"})
    calls = []
    report = asyncio.run(
        recipes.run(recipe, progress, runner_that_must_not_run(calls), 1.0, lambda p: None)
    )
    assert report.finished and calls


def test_a_yes_given_at_the_step_counts_for_that_one_run_only(tmp_path):
    recipe = recipes.parse(ASKING, "r")
    progress = recipes.new_progress(recipe, {"input": "x"})
    calls = []
    asked = []

    async def says_yes(step):
        asked.append(step.number)
        return True

    runner = runner_that_must_not_run(calls)
    runner.ask = says_yes
    report = asyncio.run(recipes.run(recipe, progress, runner, 1.0, lambda p: None))
    assert asked == ["1"] and calls and report.finished
    # Nothing is kept: the same recipe, started again, asks again.
    assert "1" not in progress.allowed
    again = recipes.new_progress(recipe, {"input": "x"})
    runner2 = runner_that_must_not_run([])
    runner2.ask = lambda step: asyncio.sleep(0, result=False)
    report = asyncio.run(recipes.run(recipe, again, runner2, 1.0, lambda p: None))
    assert not report.finished and report.stop.reason == "waits for your yes"


def test_a_no_at_the_step_stops_the_run_and_runs_nothing(tmp_path):
    recipe = recipes.parse(ASKING, "r")
    progress = recipes.new_progress(recipe, {"input": "x"})
    calls = []
    runner = runner_that_must_not_run(calls)
    runner.ask = lambda step: asyncio.sleep(0, result=False)
    report = asyncio.run(recipes.run(recipe, progress, runner, 1.0, lambda p: None))
    assert calls == [] and not report.finished
