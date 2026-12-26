# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tasks that need nothing from each other run side by side, each in a copy of its own."""

import asyncio
import subprocess
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console

from anka.agent import specs
from anka.cli import together
from anka.cli.specs import run_waves
from anka.cli.worktree import WorktreeError
from anka.execution.validation import ValidationReport, ValidationStatus

PLAN = """\
# Implementation Plan

- [ ] 1. Add the function
  - needs: none
- [ ] 2. Show the sum
  - needs: none
- [ ] 3. Both together
  - needs: 1, 2
"""


class Fake:
    """An executor that writes one file for the task it is given, and reports it applied."""

    def __init__(self, root, log):
        self.root, self.log = Path(root), log
        self.last_outcome = None

    async def execute_autonomous_task(self, request, approval_mode, max_budget_usd):
        number = request.split("Carry out task ")[1].split(" ")[0]
        name = f"task{number}.py"
        self.log.append((self.root.name, number))
        (self.root / name).write_text(f"T{number} = 1\n", encoding="utf-8")
        self.last_outcome = type(
            "Outcome",
            (),
            {
                "status": "applied",
                "files": [name],
                "diff": f"+++ b/{name}\n+T{number} = 1\n",
                "validation": ValidationReport(ValidationStatus.PASSED, commands=["pytest -q"]),
                "tests_prove_change": True,
                "checkpoint_id": None,
                "usage": type("Usage", (), {"cost_usd": 0.01})(),
            },
        )()
        return True


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(
        together,
        "_test",
        lambda _scratch, _timeout: ValidationReport(ValidationStatus.PASSED, commands=["t"]),
    )
    git = ["git", "-c", "user.name=T", "-c", "user.email=t@localhost", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    subprocess.run([*git, "add", "-A"], cwd=root, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "start"], cwd=root, check=True)
    folder = root / specs.FOLDER / "adder"
    folder.mkdir(parents=True)
    (folder / "requirements.md").write_text("# Requirements Document\n", encoding="utf-8")
    (folder / "design.md").write_text("# Design\n", encoding="utf-8")
    (folder / "tasks.md").write_text(PLAN, encoding="utf-8")
    return root


def run(root, parallel, log):
    console = Console(file=StringIO(), color_system=None, width=120)
    spec = specs.find_spec(root, "adder")
    done = asyncio.run(
        run_waves(
            spec,
            console,
            lambda folder: Fake(folder, log),
            parallel=parallel,
            budget_usd=5.0,
        )
    )
    return done, console.file.getvalue()


def test_a_wave_runs_side_by_side_in_copies_and_comes_in_together(repo):
    log = []
    done, printed = run(repo, 2, log)
    assert done, printed
    # The first wave ran in copies, not in the main folder; the last task ran after them.
    assert {number for _, number in log[:2]} == {"1", "2"}
    assert all(folder != repo.name for folder, number in log[:2])
    assert (repo / "task1.py").is_file() and (repo / "task2.py").is_file()
    assert (repo / "task3.py").is_file()
    tasks = specs.find_spec(repo, "adder").plan()
    assert all(task.done for task in tasks.tasks.values())
    records = specs.load_state(specs.find_spec(repo, "adder"))["tasks"]
    assert set(records) == {"1", "2", "3"} and records["1"]["files"] == ["task1.py"]


def test_one_at_a_time_when_parallel_is_one(repo):
    log = []
    done, _printed = run(repo, 1, log)
    assert done
    assert [number for _, number in log] == ["1", "2", "3"]
    assert all(folder == repo.name for folder, _ in log)


def test_a_wave_that_does_not_come_in_together_is_run_again_one_after_another(repo, monkeypatch):
    def refuse(_cwd, _names):
        raise WorktreeError("These copies do not work together")

    monkeypatch.setattr(together, "bring_in", refuse)
    log = []
    done, printed = run(repo, 2, log)
    assert done, printed
    assert "do not work together" in printed
    # Both copies ran, then both tasks ran again in the main folder.
    assert [number for _, number in log[2:4]] == ["1", "2"]
    assert all(folder == repo.name for folder, _ in log[2:])
    assert (repo / "task1.py").is_file() and (repo / "task2.py").is_file()


def test_a_task_that_needs_another_is_not_started_before_it(repo):
    spec = specs.find_spec(repo, "adder")
    plan = spec.plan()
    assert [task.number for task in plan.tasks.values() if plan.ready(task)] == ["1", "2"]
    assert specs.spec_map(repo, spec)["waves"] == [["1", "2"], ["3"]]


def test_a_task_in_a_wave_is_marked_running_while_it_runs_and_unmarked_when_cut_off(repo):
    # The waves mark a task the way `anka spec run` does, also when the run is cancelled.
    import io

    from rich.console import Console

    from anka.cli import specs as cli_specs

    spec = specs.find_spec(repo, "adder")
    seen = {}

    class Cut(Exception):
        pass

    class Executor:
        last_outcome = None

        async def execute_autonomous_task(self, request, **options):
            seen["running"] = specs.load_state(spec).get("tasks", {}).get("1", {}).get("running")
            raise Cut()

    task = spec.plan().tasks["1"]
    console = Console(file=io.StringIO())
    with pytest.raises(Cut):
        asyncio.run(cli_specs._one_in_main(spec, console, lambda root: Executor(), task, 1.0))
    assert seen["running"]  # Marked while it ran, by this process.
    assert "running" not in specs.load_state(spec).get("tasks", {}).get("1", {})
