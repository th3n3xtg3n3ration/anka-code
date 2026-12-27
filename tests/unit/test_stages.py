# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Stages: a fresh start each, the plan and the cut notes only, and a run that stops anywhere
goes on from the last saved stage."""

import json

import pytest

from anka.execution.stages import StageRun, cut, parse_stages, prompt_for, run_stages

PLAN = "## Stage 1: parse\nread the file\n## Stage 2: store\nwrite it\n## Stage 3: test\nrun it\n"


class Stop(Exception):
    """Stands in for a kill of the process at one point."""


def test_a_plan_splits_into_its_stages():
    assert [s.splitlines()[0] for s in parse_stages(PLAN)] == [
        "## Stage 1: parse",
        "## Stage 2: store",
        "## Stage 3: test",
    ]
    assert parse_stages("no stages here") == []


def test_a_prompt_holds_its_stage_and_the_cut_notes_only():
    prompt = prompt_for("## Stage 2: store\nwrite it\n", "NOTES", 128_000)
    assert "write it" in prompt and "NOTES" in prompt and "Stage 1" not in prompt


def test_a_long_stage_is_cut_in_its_prompt_too():
    long_stage = "## Stage 1: big\n" + "y" * 100_000
    prompt = prompt_for(long_stage, "", 1000)
    assert len(prompt) < 4000 and "cut to fit the window" in prompt


def test_long_text_is_cut_to_a_share_of_the_window():
    text = "x" * 100_000
    assert len(cut(text, 1000)) <= 1000 and "cut to fit" in cut(text, 1000)
    assert cut("short", 1000) == "short"
    small = prompt_for("s", text, 1000)
    assert len(small) < 4000


def test_a_clean_run_does_every_stage_once_with_a_fresh_prompt_each_time(tmp_path):
    seen = []

    def run_stage(prompt):
        seen.append(prompt)
        return f"notes {len(seen)}"

    assert run_stages(PLAN, tmp_path, run_stage) == 3
    assert len(seen) == 3
    assert "Stage 2" not in seen[0] and "notes 1" in seen[1] and "notes 1" not in seen[0]
    assert json.loads((tmp_path / "state.json").read_text(encoding="utf-8")) == {
        "done": 3,
        "notes": "notes 3",
    }


POINTS = 10  # Each stage has a start and an end point: a plan of five stages has ten.
FIVE = PLAN + "## Stage 4: review\nread it\n## Stage 5: ship\nsend it\n"


@pytest.mark.parametrize("point", range(POINTS))
def test_a_kill_at_any_point_still_ends_right_on_the_next_run(tmp_path, point):
    count = {"n": 0}

    def checkpoint(_where):
        if count["n"] == point:
            count["n"] += 1
            raise Stop()
        count["n"] += 1

    def run_stage(prompt):
        return f"after {prompt.splitlines()[1][:20]}"

    with pytest.raises(Stop):
        run_stages(FIVE, tmp_path, run_stage, checkpoint=checkpoint)
    assert run_stages(FIVE, tmp_path, run_stage) == 5
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["done"] == 5
    leftovers = [p.name for p in tmp_path.iterdir() if p.name != "state.json"]
    assert leftovers == []  # No half file of a save is left behind.


def test_a_damaged_state_starts_from_the_first_stage(tmp_path):
    (tmp_path / "state.json").write_text("{broken", encoding="utf-8")
    assert StageRun(tmp_path).load() == (0, "")
    assert run_stages(PLAN, tmp_path, lambda prompt: "ok") == 3


def test_a_saved_stage_is_not_run_again(tmp_path):
    StageRun(tmp_path).save(2, "kept")
    seen = []
    assert run_stages(PLAN, tmp_path, lambda prompt: seen.append(prompt) or "new") == 3
    assert len(seen) == 1
    assert "run it" in seen[0] and "kept" in seen[0] and "write it" not in seen[0]
