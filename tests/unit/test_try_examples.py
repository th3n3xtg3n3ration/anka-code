# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""tools/try_examples.py: the examples check on the solutions of a bench run, with a scripted model."""

import json
import sys
from pathlib import Path

import pytest

from anka.bench_tasks import ALL_TASKS
from anka.execution.changes import FileChange, as_patch
from anka.execution.validation import WorkspaceValidator
from tests.unit import test_examples as examples_tests
from tests.unit.test_agent import needs_sandbox

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
import try_examples  # noqa: E402

BY_NAME = {task.name: task for task in ALL_TASKS}


def result_of(task_name, texts):
    """The diff that ``anka bench`` would store for a solution that writes these texts."""
    task = BY_NAME[task_name]
    changes = []
    for name, text in texts.items():
        before = task.files.get(name)
        changes.append(FileChange(name, None if before is None else before.encode(), text.encode()))
    return {"task": task_name, "diff": as_patch(changes)}


@pytest.fixture
def python(monkeypatch):
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _m=("pytest",): sys.executable
    )


async def passing_judge(task, root):
    return ""


async def test_a_result_that_does_not_name_a_task_is_skipped():
    rows = await try_examples.run({"results": [{"task": "nope", "diff": ""}]}, None)
    assert rows == []


@pytest.mark.parametrize("bad", ["not a diff at all"])
async def test_a_diff_that_does_not_apply_is_reported(monkeypatch, bad):
    monkeypatch.setattr(try_examples, "judge", passing_judge)
    rows = await try_examples.run({"results": [{"task": "env-settings", "diff": bad}]}, None)
    assert rows[0].solved is False and "does not apply" in rows[0].reason


@needs_sandbox
@pytest.mark.parametrize("name", ["env-settings"])
@pytest.mark.parametrize("right", [True, False])
async def test_the_examples_of_a_bench_result_are_counted_and_failures_named(
    monkeypatch, python, name, right
):
    monkeypatch.setattr(try_examples, "judge", passing_judge)
    loader = examples_tests.LOADER_SOLUTION if right else examples_tests.WRONG_LOADER
    result = result_of(name, {"appconf/loader.py": loader})

    async def ask(_system, _text):
        return examples_tests.env_examples()

    rows = await try_examples.run({"results": [result]}, ask)
    row = rows[0]
    assert row.solved is True and row.line().startswith("env-settings: solved")
    if right:
        assert (row.kept, row.failing) == (4, [])
    else:
        assert row.kept == 2
        assert row.failing == [examples_tests.ENV_QUOTES[1], examples_tests.ENV_QUOTES[3]]


async def test_a_task_the_judge_rejects_is_not_solved(monkeypatch, python):
    async def rejecting(task, root):
        return "the hidden tests fail"

    monkeypatch.setattr(try_examples, "judge", rejecting)
    result = result_of("env-settings", {"appconf/loader.py": examples_tests.WRONG_LOADER})

    async def ask(_system, _text):
        return examples_tests.env_examples()

    rows = await try_examples.run({"results": [result]}, ask)
    assert rows[0].solved is False and rows[0].reason == "the hidden tests fail"


@needs_sandbox
def test_the_command_line_prints_one_line_per_task(monkeypatch, capsys, tmp_path, python):
    monkeypatch.setattr(try_examples, "judge", passing_judge)
    result = result_of("env-settings", {"appconf/loader.py": examples_tests.LOADER_SOLUTION})
    results = tmp_path / "results.json"
    results.write_text(json.dumps({"results": [result]}), encoding="utf-8")

    async def ask(_system, _text):
        return examples_tests.env_examples()

    monkeypatch.setattr(try_examples, "model_ask", lambda _model: ask)
    assert try_examples.main([str(results), "--model", "scripted"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("env-settings: solved; examples passed 4; failing: none")
