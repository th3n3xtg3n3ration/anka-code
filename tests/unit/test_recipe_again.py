# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A recipe run again: only the failed step, the steps after it or waiting for it, and changed ones."""

import asyncio
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from anka.agent import recipes, trust
from anka.agent.recipes import Outcome, RecipeError, Runner
from anka.cli.main import app

READER = "## 1. Find the places\nagent: reader\n\nLook at {input}.\n"
READER_2 = "## 2. Read the tests\nagent: reader\n\nRead the tests of {input}.\n"
WRITER = "## 3. Change it\nneeds: 1, 2\ncheck: pytest -q tests\ntries: 1\n\nFix {input}.\n"


def recipe_of(*steps, reader=READER):
    text = "description: Check a change\ninputs: [input]\n\n" + "\n".join(
        steps if steps else (reader, READER_2, WRITER)
    )
    return recipes.parse(text, "again")


def run_stops_at_writer(recipe, progress, fail_writer=True):
    """Runs the recipe; the writer fails the first time when fail_writer is set."""
    seen = []

    async def do(request, agent, budget, _check=""):
        seen.append(request.split()[0])
        if request.startswith("Fix") and fail_writer:
            return Outcome(ok=False, reason="planned")
        return Outcome(ok=True, text=f"{request.split()[0]} done", checkpoint="cp-" + request[:4])

    async def check(_command):
        return True, ""

    report = asyncio.run(recipes.run(recipe, progress, Runner(do, check), 9.0, lambda p: None))
    return report, seen


def test_a_failed_step_and_those_after_it_or_waiting_for_it_are_the_ones_again():
    recipe = recipe_of()
    progress = recipes.new_progress(recipe, {"input": "core"})
    progress.done = {"1": "a"}
    progress.failed = "2"
    assert recipes.plan_again(recipe, progress) == ["2", "3"]  # Step 1 passed and stays.
    progress.done = {"1": "a", "2": "b"}
    progress.failed = "3"
    assert recipes.plan_again(recipe, progress) == ["3"]


def test_a_finished_step_whose_text_changed_runs_again_with_those_after_it():
    recipe = recipe_of()
    progress = recipes.new_progress(recipe, {"input": "core"})
    report, _seen = run_stops_at_writer(recipe, progress, fail_writer=False)
    assert report.finished
    assert recipes.plan_again(recipe, progress) == []  # Nothing failed, nothing changed.
    changed = recipe_of(READER.replace("Look at", "Look closely at"), READER_2, WRITER)
    assert recipes.plan_again(changed, progress) == ["1", "2", "3"]


def test_again_runs_the_failed_step_only_and_keeps_the_passed_ones():
    recipe = recipe_of()
    progress = recipes.new_progress(recipe, {"input": "core"})
    report, _seen = run_stops_at_writer(recipe, progress)
    assert not report.finished and progress.failed == "3"
    assert set(progress.done) == {"1", "2"}
    taken_back = []
    runner = Runner(
        do=lambda *args: None,
        check=None,
        undo=taken_back.append,
    )
    assert recipes.again(recipe, progress, runner) == ["3"]
    assert taken_back == []  # The failed step kept no change.
    report, seen = run_stops_at_writer(recipe, progress, fail_writer=False)
    assert report.finished and seen == ["Fix"]


def test_again_takes_back_the_kept_changes_of_the_steps_it_starts_over_newest_first():
    recipe = recipe_of()
    progress = recipes.new_progress(recipe, {"input": "core"})
    progress.done = {"1": "a", "2": "b", "3": "c"}
    progress.checkpoints = {"2": "cp-two", "3": "cp-three"}
    progress.texts = {"1": "x", "2": "x", "3": "x"}  # Old texts: all count as changed.
    taken_back = []
    runner = Runner(do=None, check=None, undo=taken_back.append)
    assert recipes.again(recipe, progress, runner) == ["1", "2", "3"]
    assert taken_back == ["cp-three", "cp-two"]
    assert progress.done == {} and progress.checkpoints == {}


def test_a_change_that_cannot_be_taken_back_keeps_its_step_and_says_which(tmp_path):
    recipe = recipe_of()
    progress = recipes.new_progress(recipe, {"input": "core"})
    progress.done = {"1": "a", "2": "b"}
    progress.checkpoints = {"2": "cp-two"}
    progress.failed = "1"

    def refuse(_checkpoint):
        raise RuntimeError("the store refused")

    with pytest.raises(RecipeError) as found:
        recipes.again(recipe, progress, Runner(do=None, check=None, undo=refuse))
    assert found.value.values == {"number": "2"}
    assert "2" in progress.done  # Kept: its change is still in the files.


def test_the_state_keeps_the_failed_step_and_the_text_of_each_finished_one(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    recipe = recipe_of()
    progress = recipes.new_progress(recipe, {"input": "core"})
    run_stops_at_writer(recipe, progress)
    recipes.save_progress(tmp_path, progress)
    stored = recipes.load_progress(tmp_path, "again")
    assert stored.failed == "3"
    assert stored.texts == progress.texts and set(stored.texts) == {"1", "2"}
    if os.name != "nt":
        mode = (Path(recipes.state_file(tmp_path, "again")).stat().st_mode) & 0o777
        assert mode == 0o600


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(trust, "allowed", lambda _root: True)
    folder = tmp_path / "project"
    (folder / ".anka" / "recipes").mkdir(parents=True)
    (folder / ".anka" / "recipes" / "again.md").write_text(
        "description: Check a change\ninputs: [input]\n\n" + READER + READER_2 + WRITER,
        encoding="utf-8",
    )
    return folder


def test_the_command_says_when_nothing_is_to_run_again(project):
    recipe = recipes.load(project, "again")
    progress = recipes.new_progress(recipe, {"input": "core"})
    progress.done = {step.number: "ok" for step in recipe.steps}
    progress.texts = {step.number: recipes.step_digest(step) for step in recipe.steps}
    recipes.save_progress(project, progress)
    result = CliRunner().invoke(app, ["recipe", "again", "again", "--root", str(project)])
    assert result.exit_code == 0, result.output
    assert "nothing to run again" in result.output


def test_the_command_names_the_steps_it_runs_again_before_it_asks(project):
    recipe = recipes.load(project, "again")
    progress = recipes.new_progress(recipe, {"input": "core"})
    progress.done = {"1": "a"}
    progress.texts = {"1": recipes.step_digest(recipe.steps[0])}
    progress.failed = "2"
    recipes.save_progress(project, progress)
    result = CliRunner().invoke(app, ["recipe", "again", "again", "--root", str(project)])
    assert "Run again: steps 2, 3" in result.output
    assert "1. Find the places" in result.output  # The passed step is shown as done, not run.
