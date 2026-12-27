# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Stages: 2 to 8 proven steps, a fresh conversation each, resumed where they stopped."""

import asyncio

import pytest

from anka.agent import stages

PLAN = """# Build it

## 1. Parser
Aim: read the file format.
Proves: python -m pytest tests/test_parse.py -q

## 2. Output
Aim: write the same format back.
Proves: python -m pytest tests/test_write.py -q
"""


class Fake:
    """Stands in for the console: counts conversations, and keeps the checkpoints of the project."""

    def __init__(self):
        self.ids = []
        self.conversations = 0
        self.asked = []
        self.notes = "notes of the last answer"
        self.fail_at = None  # Stage index whose command does not pass.
        self.kill_at = None  # Stage index where the run is killed once.
        self.killed = False

    async def new_conversation(self):
        self.conversations += 1

    def checkpoint_ids(self):
        return list(self.ids)

    def notes_of(self):
        return self.notes

    async def go(self, index, request):
        self.asked.append((index, request))
        self.ids.append(f"cp-{index}-{len(self.ids)}")
        if self.kill_at == index and not self.killed:
            self.killed = True
            raise KeyboardInterrupt  # As a killed process stops in the middle of a stage.
        return index != self.fail_at


def _run(fake, state, stage_list, path):
    return asyncio.run(
        stages.run(
            stage_list,
            state,
            lambda st: stages.save(path, st),
            fake.new_conversation,
            fake.checkpoint_ids,
            fake.notes_of,
            fake.go,
        )
    )


@pytest.fixture
def saved_path(tmp_path):
    return tmp_path / "state.json"


def test_a_plan_has_two_to_eight_complete_stages():
    found = stages.parse(PLAN)
    assert [s.title for s in found] == ["1. Parser", "2. Output"]
    assert found[0].command == "python -m pytest tests/test_parse.py -q"
    with pytest.raises(stages.StageError):
        stages.parse("## Only one\nAim: a\nProves: x\n")
    nine = "".join(f"## s{n}\nAim: a\nProves: x\n" for n in range(9))
    with pytest.raises(stages.StageError):
        stages.parse(nine)
    with pytest.raises(stages.StageError, match="Proves"):
        stages.parse("## a\nAim: a\n## b\nAim: b\nProves: y\n")
    with pytest.raises(stages.StageError):
        stages.parse("## a\nAim: " + "x" * 400 + "\nProves: y\n## b\nAim: b\nProves: y\n")


def test_the_next_stage_reads_the_plan_and_the_capped_notes():
    found = stages.parse(PLAN)
    text = stages.request_for(found, 1, "Z" * (stages.MAX_NOTES + 500) + "END")
    assert "Stage 2 of 2: 2. Output" in text and "write the same format back" in text
    assert "1. Parser" in text  # The headings are there for orientation.
    assert text.endswith("later stages come in their own conversations.")
    assert text.count("Z") == stages.MAX_NOTES - len(
        "END"
    )  # The cap holds; the end of the notes stays.
    assert text.count("END") == 1


def test_every_stage_runs_in_its_own_conversation(saved_path):
    fake = Fake()
    state = stages.State(plan_hash=stages.plan_hash(PLAN))
    assert _run(fake, state, stages.parse(PLAN), saved_path) is True
    assert fake.conversations == 2
    assert sorted(state.done) == ["0", "1"]
    assert state.current == 2 and state.open is None
    # The notes of stage 1 are in stage 2's request, and only those.
    assert "notes of the last answer" in fake.asked[1][1]
    assert "notes of the last answer" not in fake.asked[0][1]


def test_a_stage_whose_command_fails_stops_the_run_there(saved_path):
    fake = Fake()
    fake.fail_at = 1
    state = stages.State(plan_hash=stages.plan_hash(PLAN))
    assert _run(fake, state, stages.parse(PLAN), saved_path) is False
    assert state.current == 1 and "0" in state.done and "1" not in state.done
    assert stages.load(saved_path, PLAN).current == 1  # Saved as the run stopped.


def test_a_run_killed_in_the_middle_of_a_stage_goes_on_there(saved_path):
    found = stages.parse(PLAN)
    fake = Fake()
    fake.kill_at = 1
    state = stages.State(plan_hash=stages.plan_hash(PLAN))
    with pytest.raises(KeyboardInterrupt):
        _run(fake, state, found, saved_path)
    resumed = stages.load(saved_path, PLAN)
    assert resumed.current == 1 and resumed.open["index"] == 1
    baseline = list(resumed.open["before"])
    assert "0" in resumed.done

    second = Fake()
    second.ids = list(fake.ids)  # The same project, with what the killed attempt changed.
    assert _run(second, resumed, found, saved_path) is True
    assert second.conversations == 1  # Stage 1 is not run again.
    assert [index for index, _ in second.asked] == [1]
    made = resumed.done["1"]["checkpoints"]
    assert set(made) >= set(
        fake.ids[len(baseline) :]
    )  # The killed attempt's changes are in the stage.
    assert not set(made) & set(baseline)


def test_a_run_killed_between_stages_goes_on_at_the_next(saved_path):
    found = stages.parse(PLAN)
    Fake()
    state = stages.State(plan_hash=stages.plan_hash(PLAN))
    _run(Fake(), state, found[:1], saved_path)  # Stage 1 finishes, then the process is gone.
    resumed = stages.load(saved_path, PLAN)
    assert resumed.current == 1 and "0" in resumed.done

    second = Fake()
    assert _run(second, resumed, found, saved_path) is True
    assert [index for index, _ in second.asked] == [1]


def test_a_changed_plan_starts_again_and_a_broken_file_is_ignored(saved_path):
    stages.save(saved_path, stages.State(plan_hash=stages.plan_hash(PLAN), current=1))
    assert stages.load(saved_path, PLAN).current == 1
    assert stages.load(saved_path, PLAN + "\n").current == 0
    saved_path.write_text("{not json", encoding="utf-8")
    assert stages.load(saved_path, PLAN).current == 0


def test_a_failed_save_keeps_the_last_whole_state(saved_path, monkeypatch):
    stages.save(saved_path, stages.State(plan_hash=stages.plan_hash(PLAN), current=1))

    def broken(*_args):
        raise OSError(28, "disk full")

    monkeypatch.setattr(stages, "atomic_write", broken)
    with pytest.raises(OSError):
        stages.save(saved_path, stages.State(plan_hash=stages.plan_hash(PLAN), current=2))
    assert stages.load(saved_path, PLAN).current == 1


def test_undo_takes_one_finished_stage_back_and_it_runs_again(saved_path):
    fake = Fake()
    state = stages.State(plan_hash=stages.plan_hash(PLAN))
    _run(fake, state, stages.parse(PLAN), saved_path)
    assert stages.undo_list(state, 1) == ["cp-0-0", "cp-1-1"]  # Stage 2 built on stage 1.
    with pytest.raises(stages.StageError):
        stages.undo_list(state, 3)
    stages.forget(state, 1)
    assert state.current == 0 and "0" not in state.done
    again = Fake()
    assert _run(again, state, stages.parse(PLAN), saved_path) is True
    assert [index for index, _ in again.asked] == [0, 1]
