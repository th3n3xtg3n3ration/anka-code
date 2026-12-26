# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka recipe`: list, check, run, continue and new, through the real command line."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from anka.agent import examples, recipes, trust
from anka.cli import recipe as cli
from anka.cli.language import t
from anka.cli.main import app
from anka.execution.validation import WorkspaceValidator
from tests.scripted import ScriptedGateway, call

DOCS = Path(__file__).resolve().parents[2] / "docs" / "recipes"
CALC = "def add(a, b):\n    return a + b\n"
TEST_OK = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"
TEST_BAD = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 6\n"
NEW_RECIPE = (
    "description: Check that the calc module adds\n\n## 1. Read it\nagent: reader\n\n"
    "Read calc.py and say what add does.\n"
)


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(trust, "allowed", lambda _root: True)  # The project's recipes are used.

    async def nothing(*_args):
        return examples.Report()

    monkeypatch.setattr(examples, "check", nothing)
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _modules: sys.executable
    )


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "project"
    (folder / "tests").mkdir(parents=True)
    (folder / "calc.py").write_text(CALC, encoding="utf-8")
    (folder / "tests" / "test_calc.py").write_text(TEST_OK, encoding="utf-8")
    (folder / ".anka" / "recipes").mkdir(parents=True)
    for name in ("review-change", "upgrade-dependency"):
        shutil.copy(DOCS / f"{name}.md", folder / ".anka" / "recipes" / f"{name}.md")
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    return folder


def use(monkeypatch, gateway):
    monkeypatch.setattr(cli, "make_gateway", lambda: gateway)


def invoke(root, *args):
    # A wide terminal, so that a line of the messages is not cut in two.
    return CliRunner().invoke(app, ["recipe", *args, "--root", str(root)], env={"COLUMNS": "400"})


def test_list_names_the_project_recipes(root):
    result = invoke(root, "list")
    assert result.exit_code == 0, result.output
    assert "review-change [project]" in result.output
    assert "upgrade-dependency [project]" in result.output


def test_check_shows_the_plan_and_runs_nothing(root):
    result = invoke(root, "check", "upgrade-dependency")
    assert result.exit_code == 0, result.output
    assert "Recipe upgrade-dependency" in result.output
    assert "check: python -m pytest -q" in result.output
    assert "Nothing ran" in result.output
    assert recipes.load_progress(root, "upgrade-dependency") is None


def test_an_unknown_recipe_is_a_plain_error(root):
    result = invoke(root, "check", "no-such")
    assert result.exit_code == 1
    assert "no-such" in result.output


def test_run_without_a_terminal_or_yes_changes_nothing(root):
    result = invoke(root, "run", "review-change", "-i", "change=x")
    assert result.exit_code == 1
    assert "Nothing runs without a yes" in result.output
    assert recipes.load_progress(root, "review-change") is None


def test_run_with_yes_uses_the_built_in_reader_only(root, monkeypatch):
    gateway = ScriptedGateway("calc.py: add returns a + b.", "Line 2 is right.", "All is well.")
    use(monkeypatch, gateway)
    result = invoke(root, "run", "review-change", "-i", "change=the calc change", "--yes")
    assert result.exit_code == 0, result.output
    assert "Recipe review-change is done" in result.output
    assert len(gateway.requests) == 3
    progress = recipes.load_progress(root, "review-change")
    assert set(progress.done) == {"1", "2", "3"}


def test_run_again_with_yes_starts_again(root, monkeypatch):
    use(monkeypatch, ScriptedGateway("a", "b", "c"))
    assert invoke(root, "run", "review-change", "-i", "change=x", "--yes").exit_code == 0
    again = ScriptedGateway("d", "e", "f")
    use(monkeypatch, again)
    result = invoke(root, "run", "review-change", "-i", "change=x", "--yes")
    assert result.exit_code == 0, result.output
    assert len(again.requests) == 3  # All three steps ran again.


def test_run_again_without_yes_or_terminal_refuses_to_pick(root, monkeypatch):
    use(monkeypatch, ScriptedGateway("a", "b", "c"))
    assert invoke(root, "run", "review-change", "-i", "change=x", "--yes").exit_code == 0
    result = invoke(root, "run", "review-change", "-i", "change=x")
    assert result.exit_code == 1
    assert "Nothing runs without a yes" in result.output


def test_a_stopped_run_goes_on_with_continue(root, monkeypatch):
    rewrite = [
        call("read_file", path="tests/test_calc.py"),
        call("write_file", path="tests/test_calc.py", content=TEST_BAD),
    ]
    use(monkeypatch, ScriptedGateway("Read.", *[rewrite, "Changed."] * 3))
    stopped = invoke(
        root, "run", "upgrade-dependency", "-i", "package=calc", "-i", "version=2", "--yes"
    )
    assert stopped.exit_code == 1
    assert "stopped" in stopped.output
    assert "anka recipe continue upgrade-dependency" in stopped.output
    assert set(recipes.load_progress(root, "upgrade-dependency").done) == {"1"}

    fixed = [
        call("read_file", path="tests/test_calc.py"),
        call("write_file", path="tests/test_calc.py", content=TEST_OK + "# fixed\n"),
    ]
    use(monkeypatch, ScriptedGateway(fixed, "Fixed.", "The pin moved."))
    went_on = invoke(root, "continue", "upgrade-dependency", "--yes")
    assert went_on.exit_code == 0, went_on.output
    assert "is done" in went_on.output
    assert set(recipes.load_progress(root, "upgrade-dependency").done) == {"1", "2", "3"}


def test_continue_without_a_run_says_so(root):
    result = invoke(root, "continue", "review-change", "--yes")
    assert result.exit_code == 1
    assert "run it first" in result.output


def test_a_changed_recipe_is_said_once_when_going_on(root, monkeypatch):
    use(monkeypatch, ScriptedGateway("a", "b", "c"))
    assert invoke(root, "run", "review-change", "-i", "change=x", "--yes").exit_code == 0
    path = root / ".anka" / "recipes" / "review-change.md"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    use(monkeypatch, ScriptedGateway())
    result = invoke(root, "continue", "review-change", "--yes")
    assert t(cli.CHANGED) in result.output
    assert result.output.count(t(cli.CHANGED)) == 1  # Said once, in one sentence.


def test_new_refuses_a_broken_file_twice_and_saves_nothing(root, monkeypatch):
    use(monkeypatch, ScriptedGateway("not a recipe", "still not a recipe"))
    result = invoke(root, "new", "check", "the", "calc", "--yes")
    assert result.exit_code == 1
    assert len(list((root / ".anka" / "recipes").glob("*.md"))) == 2


def test_new_writes_after_a_fixed_second_try_and_never_overwrites(root, monkeypatch):
    use(monkeypatch, ScriptedGateway("broken", NEW_RECIPE))
    first = invoke(root, "new", "say", "what", "calc", "does", "--yes")
    assert first.exit_code == 0, first.output
    saved = root / ".anka" / "recipes" / "check-that-the-calc-module-adds.md"
    assert saved.read_text(encoding="utf-8") == NEW_RECIPE

    use(monkeypatch, ScriptedGateway(NEW_RECIPE))
    second = invoke(root, "new", "say", "what", "calc", "does", "--yes")
    assert second.exit_code == 0, second.output
    assert saved.read_text(encoding="utf-8") == NEW_RECIPE
    assert (root / ".anka" / "recipes" / "check-that-the-calc-module-adds-2.md").exists()


def test_new_without_yes_or_terminal_saves_nothing(root, monkeypatch):
    use(monkeypatch, ScriptedGateway(NEW_RECIPE))
    result = invoke(root, "new", "say", "what", "calc", "does")
    assert result.exit_code == 1
    assert "Nothing runs without a yes" in result.output
    assert len(list((root / ".anka" / "recipes").glob("*.md"))) == 2


def test_new_saved_with_yes_is_trusted_from_then_on(root, monkeypatch):
    use(monkeypatch, ScriptedGateway(NEW_RECIPE))
    assert invoke(root, "new", "say", "what", "calc", "does", "--yes").exit_code == 0
    relative = ".anka/recipes/check-that-the-calc-module-adds.md"
    trusted = trust._load()[0][trust._key(root)]
    assert relative in trusted
    assert recipes.load(root, "check-that-the-calc-module-adds").description == (
        "Check that the calc module adds"
    )
