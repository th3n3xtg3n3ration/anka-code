# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Recipes: parsing with plain errors, order of steps, checks with a second try, stop and go on."""

import asyncio
import os
import sys
from pathlib import Path

import pytest

from anka.agent import recipes, trust
from anka.agent.recipes import Outcome, RecipeError, Runner


def text_of(*steps, head="description: Check a change\n"):
    return head + "\n" + "\n".join(steps)


READER = "## 1. Find the places\nagent: reader\n\nLook at {input}.\n"
READER_2 = "## 2. Read the tests\nagent: reader\n\nRead the tests of {input}.\n"
WRITER = "## 3. Change it\nneeds: 1, 2\ncheck: pytest -q tests\ntries: 2\n\nFix {input} with {result of 1}.\n"  # noqa: E501
# The writer alone, and the writer after the first reader only: the steps it names must exist.
WRITER_ALONE = WRITER.replace("needs: 1, 2\n", "").replace(" with {result of 1}", "")
WRITER_AFTER_READER = WRITER.replace("needs: 1, 2\n", "needs: 1\n")


def run_with(recipe, runner, budget=10.0, progress=None, saved=None):
    progress = progress or recipes.new_progress(recipe, {"input": "core"})
    saves = saved if saved is not None else []
    report = asyncio.run(
        recipes.run(recipe, progress, runner, budget, lambda p: saves.append(dict(p.done)))
    )
    return report, progress


def test_a_recipe_reads_its_steps_and_settings():
    recipe = recipes.parse(
        text_of(READER, READER_2, WRITER, head="description: Fix\ninputs: [input]\n"), "fix"
    )
    assert recipe.inputs == ("input",)
    first, _, third = recipe.steps  # noqa: F841
    assert (first.number, first.agent, first.reader) == ("1", "reader", True)
    assert third.needs == ("1", "2") and third.check == "pytest -q tests" and third.tries == 2
    assert first.task == "Look at {input}."


@pytest.mark.parametrize(
    "text, line, message",
    [
        ("description: x\n\n## 1. A\nmodel: gpt\nDo it\n", "line 4", "not allowed"),
        ("description: x\n\n## 1. A\nprovider: p\nDo it\n", "line 4", "not allowed"),
        ("description: x\nserver: s\n\n## 1. A\nDo it\n", "line 2", "not allowed"),
        ("description: x\n\n## 1. A\nsoon: 3\nDo it\n", "line 4", "unknown key 'soon'"),
        ("description: x\nfoo: 1\n\n## 1. A\nDo it\n", "line 2", "unknown key 'foo'"),
        ("description: x\n\n## 1. A\nDo it\n## 1. B\nDo more\n", "line 5", "step 1 is given twice"),
        ("description: x\n\n## 1. A\nneeds: 2\nDo\n## 2. B\nneeds: 1\nDo\n", "", "wait"),
        ("description: x\n\n## 1. A\ntries: 4\nDo it\n", "line 4", "from 1 to 3"),
        ("description: x\n\n## 1. A\nneeds: 9\nDo it\n", "", "needs step 9"),
        ("description: x\n\n## A\nDo it\n", "line 3", "## 1. Title"),
        ("description: x\n\n## 1. A\nagent: ../x\nDo it\n", "line 4", "agent is the name"),
        ("description: x\n\n## 1. A\ncheck:\nDo it\n", "line 4", "check is a command"),
        ("description: x\n\n## 1. A\n\n", "line 3", "says nothing"),
        ("description: x\ninputs: a, b\n\n## 1. A\nDo\n", "line 2", "inputs are a list"),
        ("description: x\n", "", "has no steps"),
        ("inputs: [a]\n\n## 1. A\nDo\n", "", "needs a description"),
        ("description: x\n\n## 1. A\nDo\n" * 1 + "## 2. B\nDo\n" * 12, "", "at most 12 steps"),
        ("description: x\n\n## 1. A\n" + "word " * 2000 + "\n", "line 3", "longer than 8 KB"),
    ],
)
def test_a_bad_recipe_names_its_line(text, line, message):
    with pytest.raises(RecipeError) as found:
        recipes.parse(text, "bad", "bad.md")
    assert message in str(found.value)
    if line:
        assert line in str(found.value)


def test_a_key_the_head_does_not_know_is_refused_even_with_a_value_of_its_own():
    with pytest.raises(RecipeError, match="not allowed"):
        recipes.parse("description: x\nbudget: 999\n\n## 1. A\nDo\n", "b")


def test_placeholders_put_in_inputs_and_quote_results_as_data():
    text = recipes.fill(
        "Fix {input}, {goal} and {result of 1}.", {"input": "core", "goal": "tests"}, {"1": "a\nb"}
    )
    assert text == "Fix core, tests and > a\n> b."
    assert recipes.fill("{unknown} stays", {}, {}) == "{unknown} stays"


def test_readers_run_side_by_side_and_writers_alone():
    recipe = recipes.parse(text_of(READER, READER_2, WRITER), "r")
    state = {"active": 0, "most": {"read": 0, "write": 0}, "order": []}

    async def do(request, agent, budget, _check=""):
        kind = "read" if agent else "write"
        state["active"] += 1
        state["most"][kind] = max(state["most"][kind], state["active"])
        await asyncio.sleep(0)  # Lets the other reader start, if it may.
        state["active"] -= 1
        state["order"].append(request.split()[0])
        return Outcome(ok=True, text=f"{kind} done", checkpoint="cp" if not agent else "")

    async def check(command):
        return True, ""

    report, progress = run_with(recipe, Runner(do, check))
    assert report.finished and set(progress.done) == {"1", "2", "3"}
    assert state["most"]["read"] == 2
    assert state["most"]["write"] == 1
    assert state["order"][-1] == "Fix"  # The writer waits for both readers.


def test_a_failed_check_gets_its_output_and_one_more_try_then_is_undone():
    recipe = recipes.parse(text_of(WRITER_ALONE, head="description: x\ninputs: [input]\n"), "w")
    requests, undone, checks = [], [], []

    async def do(request, agent, budget, _check=""):
        requests.append(request)
        return Outcome(ok=True, text="fixed", cost=0.5, checkpoint=f"cp{len(requests)}")

    async def check(command):
        checks.append(command)
        return (len(checks) > 1), "FAILED test_core"

    report, progress = run_with(recipe, Runner(do, check, undone.append))
    assert report.finished
    assert len(requests) == 2 and "FAILED test_core" in requests[1]
    assert undone == []  # The first try's change stayed: the second one repairs it.
    assert progress.checkpoints == {"3": "cp2"}
    assert progress.spent == pytest.approx(1.0)


def test_a_check_that_fails_every_try_stops_the_run_and_says_why():
    recipe = recipes.parse(text_of(WRITER_ALONE, head="description: x\ninputs: [input]\n"), "w")
    undone = []

    async def do(request, agent, budget, _check=""):
        return Outcome(ok=True, text="x", checkpoint="cp")

    async def check(command):
        return False, "boom"

    report, progress = run_with(recipe, Runner(do, check, undone.append))
    assert not report.finished and report.stop.reason == "check"
    assert report.stop.number == "3" and report.stop.output == "boom"
    assert undone == ["cp", "cp"] and progress.done == {}  # Both tries' changes, newest first.


def test_a_step_that_does_not_apply_stops_the_run_and_keeps_the_steps_before():
    recipe = recipes.parse(
        text_of(READER, WRITER_AFTER_READER, head="description: x\ninputs: [input]\n"), "w"
    )

    async def do(request, agent, budget, _check=""):
        if agent:
            return Outcome(ok=True, text="found the places")
        return Outcome(ok=False, reason="planned")

    async def check(command):
        return True, ""

    report, progress = run_with(recipe, Runner(do, check))
    assert not report.finished and report.stop.reason == "planned" and report.stop.number == "3"
    assert progress.done == {"1": "found the places"}


def test_a_budget_used_up_stops_before_the_next_step(tmp_path):
    recipe = recipes.parse(
        text_of(READER, WRITER_AFTER_READER, head="description: x\ninputs: [input]\n"), "w"
    )

    async def do(request, agent, budget, _check=""):
        return Outcome(ok=True, text="t", cost=2.0)

    async def check(command):
        return True, ""

    report, progress = run_with(recipe, Runner(do, check), budget=1.0)
    assert not report.finished and report.stop.reason == "budget"


def test_a_run_that_stops_can_go_on_from_the_first_step_not_done(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    recipe = recipes.parse(
        text_of(READER, WRITER_AFTER_READER, head="description: x\ninputs: [input]\n"), "go"
    )
    seen, failing = [], [True]

    async def do(request, agent, budget, _check=""):
        seen.append(request.split()[0])
        if request.startswith("Fix") and failing[0]:
            failing[0] = False
            return Outcome(ok=False, reason="planned", cost=0.5)
        return Outcome(ok=True, text="ok", checkpoint="cp")

    async def check(command):
        return True, ""

    progress = recipes.new_progress(recipe, {"input": "core"})
    first = asyncio.run(
        recipes.run(
            recipe, progress, Runner(do, check), 9.0, lambda p: recipes.save_progress(tmp_path, p)
        )
    )
    assert not first.finished
    saved = recipes.load_progress(tmp_path, "go")
    assert saved is not None and set(saved.done) == {"1"}
    assert saved.spent == pytest.approx(0.5)  # The money of the stopped step is not forgotten.
    assert saved.inputs == {"input": "core"}
    seen.clear()
    second = asyncio.run(
        recipes.run(
            recipe, saved, Runner(do, check), 9.0, lambda p: recipes.save_progress(tmp_path, p)
        )
    )
    assert second.finished and seen == ["Fix"]  # Only the step that did not finish runs again.


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no Unix file modes")
def test_the_state_is_kept_only_for_its_user(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    recipe = recipes.parse(text_of(READER, head="description: x\n"), "mode")
    recipes.save_progress(tmp_path, recipes.new_progress(recipe, {}))
    mode = os.stat(recipes.state_file(tmp_path, "mode")).st_mode & 0o777
    assert mode == 0o600


def test_a_changed_recipe_is_told_by_its_digest(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    first = recipes.parse(text_of(READER, head="description: x\n"), "c")
    recipes.save_progress(tmp_path, recipes.new_progress(first, {}))
    changed = recipes.parse(text_of(READER, head="description: y\n"), "c")
    saved = recipes.load_progress(tmp_path, "c")
    assert saved is not None and saved.digest == first.digest != changed.digest


def test_inputs_must_be_given_by_name():
    recipe = recipes.parse(text_of(READER, head="description: x\ninputs: [file, goal]\n"), "i")
    assert recipes.inputs_of(recipe, ["file=a", "goal=b"]) == {"file": "a", "goal": "b"}
    with pytest.raises(RecipeError, match="needs the input goal"):
        recipes.inputs_of(recipe, ["file=a"])
    with pytest.raises(RecipeError, match="no input named"):
        recipes.inputs_of(recipe, ["file=a", "goal=b", "x=1"])
    with pytest.raises(RecipeError, match="written name=value"):
        recipes.inputs_of(recipe, ["file"])


def test_the_own_folder_is_used_and_a_project_is_used_only_after_a_yes(tmp_path, monkeypatch):
    own, root = tmp_path / "own", tmp_path / "project"
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(own))
    (own / "recipes").mkdir(parents=True)
    (own / "recipes" / "mine.md").write_text(text_of(READER, head="description: mine\n"))
    (root / ".anka" / "recipes").mkdir(parents=True)
    (root / ".anka" / "recipes" / "theirs.md").write_text(
        text_of(READER, head="description: theirs\n")
    )
    monkeypatch.setitem(trust._decided, str(root.resolve()), False)
    assert recipes.load(root, "mine").own is True
    with pytest.raises(RecipeError, match="There is no recipe named theirs"):
        recipes.load(root, "theirs")
    monkeypatch.setitem(trust._decided, str(root.resolve()), True)
    assert recipes.load(root, "theirs").own is False


def test_a_project_recipe_is_a_steering_file_for_trust(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    (tmp_path / "p" / ".anka" / "recipes").mkdir(parents=True)
    (tmp_path / "p" / ".anka" / "recipes" / "r.md").write_text("description: x\n")
    assert ".anka/recipes/r.md" in trust.fingerprints(tmp_path / "p")


def test_a_recipe_link_out_of_the_project_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    outside = tmp_path / "secret.md"
    outside.write_text(text_of(READER, head="description: x\n"))
    root = tmp_path / "p"
    (root / ".anka" / "recipes").mkdir(parents=True)
    link = root / ".anka" / "recipes" / "out.md"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("this system cannot make links here")
    monkeypatch.setitem(trust._decided, str(root.resolve()), True)
    with pytest.raises(RecipeError, match="link out of the project"):
        recipes.load(root, "out")


def test_the_list_names_files_that_cannot_be_read(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    (tmp_path / "anka" / "recipes").mkdir(parents=True)
    (tmp_path / "anka" / "recipes" / "broken.md").write_text("no head here\n")
    found, broken = recipes.list_all(tmp_path / "p")
    assert found == [] and len(broken) == 1 and broken[0].text.startswith("{label}")


def test_the_example_recipes_in_the_docs_are_valid():
    folder = Path(__file__).resolve().parents[2] / "docs" / "recipes"
    found = {path.stem: path for path in folder.glob("*.md")}
    assert set(found) == {"review-change", "write-tests", "upgrade-dependency"}
    for name, path in found.items():
        recipe = recipes.parse(path.read_text(encoding="utf-8"), name, path.name, own=True)
        assert 1 <= len(recipe.steps) <= recipes.MAX_STEPS
        assert all(step.task for step in recipe.steps)


def test_a_result_of_an_earlier_step_is_a_need_by_itself():
    recipe = recipes.parse(
        "description: x\n\n## 1. Read\nagent: reader\nRead it.\n\n## 2. Use it\nUse this: {result of 1}\n",
        "n",
    )
    assert recipe.step("2").needs == ("1",)
    assert recipes.ready(recipe, {}) == [recipe.step("1")]


@pytest.mark.parametrize(
    "text, message",
    [
        ("description: x\n\n## 1. A\nUse {result of 2}\n\n## 2. B\nDo\n", "a later step"),
        ("description: x\n\n## 1. A\nUse {result of 1}\n", "a later step"),
        ("description: x\n\n## 1. A\nDo\n\n## 2. B\nUse {result of 9}\n", "not a step"),
    ],
)
def test_a_result_of_a_later_or_unknown_step_names_its_line(text, message):
    with pytest.raises(RecipeError, match=message) as found:
        recipes.parse(text, "r", "r.md")
    assert "r.md line" in str(found.value)


def test_a_refused_take_back_keeps_the_files_and_says_so():
    recipe = recipes.parse(text_of(WRITER_ALONE, head="description: x\ninputs: [input]\n"), "k")

    async def do(request, agent, budget, _check=""):
        return Outcome(ok=True, text="x", checkpoint="cp")

    async def check(command):
        return False, "boom"

    def refuse(checkpoint):
        raise RuntimeError("the files were changed meanwhile")

    report, progress = run_with(recipe, Runner(do, check, refuse))
    assert report.stop is not None and report.stop.kept is True
    assert progress.done == {}


def test_a_take_back_is_newest_first_and_stops_at_a_refusal():
    recipe = recipes.parse(text_of(WRITER_ALONE, head="description: x\ninputs: [input]\n"), "k")
    undone, tries = [], []

    async def do(request, agent, budget, _check=""):
        tries.append(1)
        return Outcome(ok=True, text="x", checkpoint=f"cp{len(tries)}")

    async def check(command):
        return False, "boom"

    def refuse_older(checkpoint):
        undone.append(checkpoint)
        if checkpoint == "cp1":
            raise RuntimeError("changed meanwhile")

    report, _ = run_with(recipe, Runner(do, check, refuse_older))
    assert undone == ["cp2", "cp1"] and report.stop.kept is True


def test_a_budget_stop_takes_back_the_tries_of_the_step():
    recipe = recipes.parse(text_of(WRITER_ALONE, head="description: x\ninputs: [input]\n"), "b")
    undone = []

    async def do(request, agent, budget, _check=""):
        return Outcome(ok=True, text="x", cost=10.0, checkpoint="cp")

    async def check(command):
        return False, "boom"

    report, _ = run_with(recipe, Runner(do, check, undone.append), budget=1.0)
    assert report.stop.reason == "budget" and undone == ["cp"]


def test_the_built_in_reader_needs_no_setup_and_an_own_one_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    found = recipes.agents_for(tmp_path / "p")
    assert found["reader"].instructions == recipes.READER_INSTRUCTIONS
    own = tmp_path / "anka" / "agents"
    own.mkdir(parents=True)
    (own / "reader.md").write_text(
        "---\nname: reader\ndescription: Mine\n---\nMy own reader.\n", encoding="utf-8"
    )
    assert recipes.agents_for(tmp_path / "p")["reader"].instructions == "My own reader."


def test_a_changed_file_of_a_finished_step_counts_as_a_change(tmp_path):
    (tmp_path / "calc.py").write_text("a = 1\n", encoding="utf-8")
    progress = recipes.Progress(name="x", digest="d")
    progress.files["1"] = {"calc.py": recipes.hash_of(tmp_path, "calc.py")}
    assert recipes.files_changed(tmp_path, progress) is False
    (tmp_path / "calc.py").write_text("a = 2\n", encoding="utf-8")
    assert recipes.files_changed(tmp_path, progress) is True
    (tmp_path / "calc.py").unlink()
    assert recipes.files_changed(tmp_path, progress) is True


def test_a_try_that_was_not_kept_gets_its_reason_in_the_next_one(tmp_path):
    recipe = recipes.parse(
        "description: d\n\n## 1. Do it\ntries: 2\n\nDo it.\n", "one", "one.md", own=True
    )
    asked = []

    async def do(request, _agent, _budget, _check):
        asked.append(request)
        return recipes.Outcome(ok=len(asked) == 2, reason="Tests failed: 1 != 2", again=True)

    async def check(_command):
        raise AssertionError("no check")

    runner = recipes.Runner(do=do, check=check, undo=lambda _name: None)
    progress = recipes.new_progress(recipe, {})
    report = asyncio.run(recipes.run(recipe, progress, runner, 1.0, lambda _progress: None))
    assert report.finished and "> Tests failed: 1 != 2" in asked[1]
