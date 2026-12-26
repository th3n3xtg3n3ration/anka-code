# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The three example recipes through the whole engine, with only the model scripted.

The writer steps run the real autonomous executor on a copy and keep a real checkpoint; the
checks are real commands in the project; a take back is a real undo of those checkpoints.
"""

import asyncio
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console

from anka.agent import examples, recipes
from anka.cli import recipe as cli
from anka.execution.checkpoint import CheckpointStore
from anka.execution.validation import WorkspaceValidator
from tests.scripted import ScriptedGateway, call

EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "recipes"
CALC = "def add(a, b):\n    return a + b\n"
TEST_OK = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"
TEST_BAD = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 6\n"
MORE = TEST_OK + "\n\ndef test_add_zero():\n    assert add(2, 0) == 2\n"
# Each try of a step must change something; the tests stay green, only the recipe's check fails.
WRONG = [f"{CALC}\n\nTRY = {n}\n" for n in (1, 2, 3)]


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))

    async def nothing(*_args):
        return examples.Report()

    monkeypatch.setattr(examples, "check", nothing)
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _modules: sys.executable
    )


def project(tmp_path):
    root = tmp_path / "project"
    (root / "tests").mkdir(parents=True)
    (root / "calc.py").write_text(CALC, encoding="utf-8")
    (root / "tests" / "test_calc.py").write_text(TEST_OK, encoding="utf-8")
    (root / "tests" / "pin.py").write_text("raise SystemExit('the pin is old')\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def rewrite(path, content):
    """Reading first is how the file tools expect a change to an existing file."""
    return [call("read_file", path=path), call("write_file", path=path, content=content)]


def text_of(request):
    parts = [getattr(request, "prompt", "") or ""]
    parts += [str(getattr(item, "content", "")) for item in getattr(request, "messages", [])]
    return "\n".join(parts)


def recipe_of(name):
    path = EXAMPLES / f"{name}.md"
    return recipes.parse(path.read_text(encoding="utf-8"), name, path.name, own=True)


def upgrade():
    """The upgrade with a check of its own, which the project's green tests say nothing about."""
    path = EXAMPLES / "upgrade-dependency.md"
    text = path.read_text(encoding="utf-8").replace(
        "check: python -m pytest -q\n", "check: python tests/pin.py\n"
    )
    return recipes.parse(text, "upgrade-dependency", path.name, own=True)


def run(root, recipe, replies, inputs, budget=10.0):
    gateway = ScriptedGateway(*replies, cost_usd=0.0)
    console = Console(file=StringIO(), color_system=None, width=120)
    progress = recipes.new_progress(recipe, inputs)
    report = asyncio.run(
        cli.carry_out(
            console,
            root,
            recipe,
            progress,
            budget,
            model=None,
            require_tests=False,
            gateway=gateway,
        )
    )
    return report, progress, gateway, console.file.getvalue()


def test_review_change_runs_three_readers_in_order_on_the_results(tmp_path):
    root = project(tmp_path)
    recipe = recipe_of("review-change")
    replies = ["calc.py: add returns a + b.", "Line 2 is right.", "Keep none; all is well."]
    report, progress, gateway, _ = run(root, recipe, replies, {"change": "the calc change"})

    assert report.finished and set(progress.done) == {"1", "2", "3"}
    assert len(gateway.requests) == 3
    # Step 2 waits for step 1 without a needs line, and quotes its result as data.
    second = text_of(gateway.requests[1])
    assert "> calc.py: add returns a + b." in second
    assert "> calc.py" not in text_of(gateway.requests[0])


def test_write_tests_repairs_a_failing_check_with_its_output_and_keeps_a_checkpoint(tmp_path):
    root = project(tmp_path)
    recipe = recipe_of("write-tests")
    replies = [
        "calc.py has add(a, b).",
        rewrite("tests/test_calc.py", TEST_BAD),
        "Wrote the test.",
        rewrite("tests/test_calc.py", MORE),
        "Fixed the test.",
    ]
    report, progress, gateway, _ = run(root, recipe, replies, {"module": "calc"})

    assert report.finished, report.stop
    assert set(progress.done) == {"1", "2"}
    # The project's own tests refused the first try before the check was even asked.
    assert any(
        "not kept" in text_of(item) or "5 == 6" in text_of(item) for item in gateway.requests
    )
    assert (root / "tests" / "test_calc.py").read_text() == MORE
    checkpoint = progress.checkpoints["2"]
    assert CheckpointStore(root).written(checkpoint)  # A real checkpoint of the step.


def test_upgrade_dependency_takes_back_every_try_when_the_last_one_fails(tmp_path):
    root = project(tmp_path)
    before = (root / "calc.py").read_bytes()
    recipe = upgrade()
    replies = ["Pinned in no file; calc.py uses add only."]
    for wrong in WRONG:  # Three tries, each changes the code and still fails the check.
        replies += [rewrite("calc.py", wrong), "Changed it."]
    report, progress, _gateway, _ = run(
        root, recipe, replies, {"package": "calc", "version": "2.0"}
    )

    assert not report.finished
    assert report.stop.number == "2" and report.stop.reason == "check"
    assert report.stop.kept is False
    assert set(progress.done) == {"1"}
    # Every try's change is taken back, so the files are as they were.
    assert (root / "calc.py").read_bytes() == before
    checkpoints = [item for item in progress.checkpoints.values()]
    assert checkpoints == []  # A stopped step does not keep its checkpoint as done.


def test_a_refused_take_back_keeps_the_files_and_the_state(tmp_path, monkeypatch):
    root = project(tmp_path)
    recipe = upgrade()
    replies = ["Read."]
    for wrong in WRONG:
        replies += [rewrite("calc.py", wrong), "Changed."]

    def refuse(_self, checkpoint_id):
        raise RuntimeError("the files were changed meanwhile")

    monkeypatch.setattr(CheckpointStore, "undo", refuse)
    report, progress, _gateway, output = run(
        root, recipe, replies, {"package": "calc", "version": "2.0"}
    )

    assert report.stop is not None and report.stop.kept is True
    assert (root / "calc.py").read_text() == WRONG[-1]  # Kept, as said.
    assert "could not be taken back" in output
    assert set(progress.done) == {"1"}  # The state of the finished step stays.
