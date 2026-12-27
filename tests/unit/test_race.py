# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A race: several models try the task at once; the tests of the others decide the winner."""

import asyncio
import subprocess
import tempfile
import time
from io import StringIO

import pytest
from rich.console import Console
from typer.testing import CliRunner

from anka.cli.main import app
from anka.execution.autonomous import AutonomousExecutor, Try
from anka.execution.changes import FileChange
from tests.plain_output import unstyle
from tests.scripted import ScriptedGateway, call
from tests.unit.test_agent import needs_commands
from tests.unit.test_unattended import (  # noqa: F401
    FIX,
    content,
    needs_sandbox,
    project,
    write,
)

NEW_TEST = "from calc import add\n\n\ndef test_{name}():\n    assert add(2, 3) == 5\n"
# Gamma's own code and test agree with each other, but not with what the others expect at 0, 0.
WRONG_TEST = "from calc import add\n\n\ndef test_gamma():\n    assert add(0, 0) == 1\n"
BETA_TEST = (
    "from calc import add\n\n\ndef test_beta():\n    assert add(2, 3) == 5\n\n\n"
    "def test_beta_zero():\n    assert add(0, 0) == 0\n"
)
WRONG_CODE = [
    call("read_file", path="calc.py"),
    call(
        "edit_file",
        path="calc.py",
        old_text="return 0",
        new_text="return a + b + (a == 0 and b == 0)",
    ),
]


class ByModel:
    """Each model follows its own script; a model in ``gates`` waits until its event is set."""

    def __init__(self, scripts, cost_usd=0.01, gates=None):
        self.scripts = {
            name: ScriptedGateway(*replies, cost_usd=cost_usd) for name, replies in scripts.items()
        }
        self.gates = gates or {}

    def default_model(self):
        return next(iter(self.scripts))

    def role_model(self, _job):
        return ""

    def check_roles(self):
        pass

    def context_window(self, _model):
        return 100_000

    async def execute_request(self, request):
        gate = self.gates.get(request.model_name)
        if gate is not None:
            await gate.wait()
        return await self.scripts[request.model_name].execute_request(request)


def racing(root, gateway, models, **options):
    executor = AutonomousExecutor(
        root_path=root,
        console=Console(file=StringIO(), color_system=None, width=160),
        gateway=gateway,
        **options,
    )
    executor.races = list(models)
    executor.max_repairs = 0
    return executor


def test_the_race_takes_two_or_three_models_from_the_command_line():
    runner = CliRunner()
    for models in ("alpha", "a,b,c,d"):
        result = runner.invoke(app, ["run", "task", "--race", models])
        assert result.exit_code != 0 and "two or three models" in unstyle(result.output)
    result = runner.invoke(app, ["run", "task", "--race", "a,b", "--model", "x"])
    assert result.exit_code != 0 and "cannot be combined with --model" in unstyle(result.output)
    result = runner.invoke(app, ["run", "task", "--race", "a,b", "--attempts", "2"])
    assert result.exit_code != 0 and "--attempts" in unstyle(result.output)


def test_no_project_file_can_set_a_race(project):  # noqa: F811
    (project / ".anka.yaml").write_text(
        "race: [alpha, beta]\nunattended:\n  race: [alpha, beta]\n", encoding="utf-8"
    )
    assert AutonomousExecutor(root_path=project).races == []  # Ignored: only --race sets it.


@needs_sandbox
async def test_the_proven_try_is_delivered_with_its_reason(project):  # noqa: F811
    gateway = ByModel(
        {
            "alpha": [FIX, "Alpha done."],
            "beta": [[*FIX, write("test_beta.py", NEW_TEST.format(name="beta"))], "Done."],
        }
    )
    executor = racing(project, gateway, ["alpha", "beta"])
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    fields = executor.last_outcome.to_dict()
    assert fields["race"]["delivered"] == "beta" and fields["try_grade"] == "proven"
    rows = {row["model"]: row for row in fields["race"]["tries"]}
    assert rows["beta"]["result"] == "delivered" and rows["alpha"]["result"] == "not_delivered"
    assert rows["alpha"]["grade"] == "tests_pass"
    assert "beta is delivered because" in fields["race"]["reason"]
    assert "return a + b" in (project / "calc.py").read_text()


@needs_sandbox
async def test_a_try_whose_own_tests_are_wrong_is_outvoted(project, monkeypatch):  # noqa: F811
    # Early stop is off here, so that every try finishes and the votes decide.
    monkeypatch.setattr(AutonomousExecutor, "_proven_and_unbeaten", _nobody)
    gateway = ByModel(
        {
            "alpha": [[*FIX, write("test_alpha.py", NEW_TEST.format(name="a"))], "Done."],
            "beta": [[*FIX, write("test_beta.py", BETA_TEST)], "Done."],
            "gamma": [[*WRONG_CODE, write("test_gamma.py", WRONG_TEST)], "Done."],
        }
    )
    executor = racing(project, gateway, ["alpha", "beta", "gamma"])
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    race = executor.last_outcome.to_dict()["race"]
    rows = {row["model"]: row for row in race["tries"]}
    assert race["delivered"] in {"alpha", "beta"}
    # Gamma's test is outvoted: it fails on the change of alpha and of beta, so it does not count.
    assert rows["alpha"]["tests_passed"] == 1 and rows["alpha"]["tests_counted"] == 1
    assert rows["gamma"]["tests_passed"] == 1 and rows["gamma"]["tests_counted"] == 2
    assert "return a + b\n" in (project / "calc.py").read_text()


async def _nobody(_self, _tries, _known):
    return None


@needs_sandbox
async def test_a_model_that_errors_does_not_stop_the_others(project):  # noqa: F811
    gateway = ByModel(
        {
            "alpha": [RuntimeError("the provider is down")],
            "beta": [[*FIX, write("test_beta.py", NEW_TEST.format(name="b"))], "Done."],
        }
    )
    executor = racing(project, gateway, ["alpha", "beta"])
    assert await executor.execute_autonomous_task("Implement add", "Autonomous")
    rows = {row["model"]: row for row in executor.last_outcome.to_dict()["race"]["tries"]}
    assert rows["alpha"]["result"] == "error"
    assert rows["alpha"]["error"] == "the provider is down"
    assert rows["beta"]["result"] == "delivered"


async def test_the_shared_budget_runs_out_in_the_middle_of_the_race(project):  # noqa: F811
    before = content(project)
    gateway = ByModel({"alpha": [FIX, "Done."], "beta": [FIX, "Done."]}, cost_usd=0.01)
    executor = racing(project, gateway, ["alpha", "beta"])
    assert not await executor.execute_autonomous_task(
        "Implement add", "Autonomous", max_budget_usd=0.015
    )
    outcome = executor.last_outcome
    assert outcome.failure == "budget"
    assert all(row["result"] == "error" for row in outcome.to_dict()["race"]["tries"])
    # One budget for both: whichever request comes second overall is the first over it.
    assert outcome.usage.requests == 3 and outcome.usage.cost_usd == pytest.approx(0.03)
    assert content(project) == before


@needs_sandbox
async def test_early_stop_stops_the_tries_that_are_still_running(project):  # noqa: F811
    stuck = asyncio.Event()  # Never set: gamma would run for ever.
    gateway = ByModel(
        {
            "alpha": [[*FIX, write("test_alpha.py", NEW_TEST.format(name="a"))], "Done."],
            "beta": [[*FIX, write("test_beta.py", NEW_TEST.format(name="b"))], "Done."],
            "gamma": [FIX, "Gamma."],
        },
        gates={"gamma": stuck},
    )
    executor = racing(project, gateway, ["alpha", "beta", "gamma"])
    assert await asyncio.wait_for(
        executor.execute_autonomous_task("Implement add", "Autonomous"), timeout=120
    )
    race = executor.last_outcome.to_dict()["race"]
    rows = {row["model"]: row for row in race["tries"]}
    assert race["delivered"] in {"alpha", "beta"}
    assert rows["gamma"]["result"] == "stopped"
    assert "return a + b" in (project / "calc.py").read_text()


@needs_sandbox
async def test_a_proven_try_that_fails_a_finished_try_is_not_stopped_early(project, monkeypatch):  # noqa: F811
    gate = asyncio.Event()  # Gamma starts only once beta has finished, so beta's tests are known.
    original = AutonomousExecutor._proven_and_unbeaten

    async def release_gamma_after_beta(self, tries, known):
        if any(item.model == "beta" and item.finished() for item in tries):
            gate.set()
        return await original(self, tries, known)

    monkeypatch.setattr(AutonomousExecutor, "_proven_and_unbeaten", release_gamma_after_beta)
    gateway = ByModel(
        {
            "beta": [[*FIX, write("test_beta.py", BETA_TEST)], "Done."],
            "gamma": [[*WRONG_CODE, write("test_gamma.py", WRONG_TEST)], "Done."],
        },
        gates={"gamma": gate},
    )
    executor = racing(project, gateway, ["beta", "gamma"])
    assert await asyncio.wait_for(
        executor.execute_autonomous_task("Implement add", "Autonomous"), timeout=120
    )
    race = executor.last_outcome.to_dict()["race"]
    rows = {row["model"]: row for row in race["tries"]}
    # Gamma is proven, but beta's tests fail on its change: the votes decide at the end instead.
    assert rows["gamma"]["grade"] == "proven" and rows["gamma"]["tests_counted"] is not None
    assert "tests of the tries that finished" not in race["reason"]
    assert rows["beta"]["result"] != "stopped" and rows["gamma"]["result"] != "stopped"


def _alive(mark):
    """Whether a program with the mark in its command runs; a sandbox has process ids of its own."""
    listed = subprocess.run(["ps", "-axww", "-o", "command="], capture_output=True, text=True)
    return mark in listed.stdout


@needs_commands
async def test_cancelling_the_race_leaves_no_process_or_copy_behind(project, tmp_path, monkeypatch):  # noqa: F811
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    # The tests say in their own copy that they run: the sandbox keeps them there.
    mark = f"anka-race-{time.time_ns()}"
    slow = (
        "import subprocess, sys\n\n\ndef test_slow():\n    open('started.txt', 'w').close()\n"
        f"    subprocess.run([sys.executable, '-c', 'import time; time.sleep(120)', '{mark}'])\n"
    )
    gateway = ByModel(
        {"alpha": [[*FIX, write("test_slow.py", slow)], "Done."], "beta": [FIX, "Beta."]},
        gates={"beta": asyncio.Event()},
    )
    executor = racing(project, gateway, ["alpha", "beta"])
    task = asyncio.ensure_future(executor.execute_autonomous_task("Implement add", "Autonomous"))
    deadline = time.monotonic() + 120
    found = []
    while not found:  # Wait until the tests of alpha are really running.
        assert time.monotonic() < deadline and not task.done(), repr(task)
        await asyncio.sleep(0.05)
        found = list(scratch.rglob("started.txt"))
    while not _alive(mark):
        assert time.monotonic() < deadline
        await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not _alive(mark)
    assert list(scratch.iterdir()) == []


async def test_a_test_that_most_changes_pass_counts_more_than_the_own_grade(project, monkeypatch):  # noqa: F811
    monkeypatch.setattr(AutonomousExecutor, "_proven_and_unbeaten", _nobody)
    executor = racing(project, ByModel({}), ["alpha", "beta", "gamma"])
    test = FileChange("test_x.py", None, b"x")
    tries = [
        Try(0, "alpha", executor, changes=[test], grade="proven"),
        Try(1, "beta", executor, changes=[test], grade="tests_pass"),
        Try(2, "gamma", executor, changes=[test], grade="tests_pass"),
    ]
    known = {(a, b): a != 0 for a in range(3) for b in range(3) if a != b}
    best, _reason = await executor._best_try(tries, known)
    assert best.model == "beta"  # Alpha's own grade is better, but the others' tests fail on it.
