# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/recipe in the console: the same engine, with the console's menus, questions and undo."""

import asyncio
import contextlib
import shutil
import subprocess
import sys
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.agent import examples, recipes, trust
from anka.agent.engine import TurnReport
from anka.cli import recipe_console
from anka.cli.commands import COMMANDS
from anka.execution.validation import WorkspaceValidator
from tests.scripted import ScriptedGateway

DOCS = Path(__file__).resolve().parents[2] / "docs" / "recipes"
TEST_OK = "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(trust, "allowed", lambda _root: True)

    async def nothing(*_args):
        return examples.Report()

    monkeypatch.setattr(examples, "check", nothing)
    monkeypatch.setattr(
        WorkspaceValidator, "_find_python_with_pytest", lambda _self, _modules: sys.executable
    )


class Screen:
    """The console's menus and one-line questions, answered in order."""

    def __init__(self, menus=(), answers=()):
        self.menus, self.answers, self.asked = list(menus), list(answers), []

    async def choose_async(self, title, options, selected=None, on_move=None):
        self.asked.append(title)
        return self.menus.pop(0) if self.menus else None

    async def ask_reason(self, title):
        self.asked.append(title)
        return self.answers.pop(0) if self.answers else ""


class Store:
    """The checkpoints of the chat: one new id for each turn that changed files."""

    def __init__(self):
        self.count, self.undone = 0, []

    def last_change(self):
        return {"id": f"c{self.count}", "files": []} if self.count else None

    def undo(self, checkpoint):
        self.undone.append(checkpoint)
        return {}


# A check that works in every shell, also in the one of Windows.
THERE = "python -c \"open('done.txt')\""


def shell_for(root, gateway, screen, writes=None):
    console = Console(file=StringIO(), color_system=None, width=400)
    store = Store()

    async def run_agent(text, mode="", typed=None, pictures=()):
        store.count += 1
        if writes is not None:
            for path, content in writes:
                (root / path).write_text(content, encoding="utf-8")
        return TurnReport(status="done", text="changed", changed=[p for p, _ in writes or []])

    confirmed = []

    async def _confirmed(shown, no=""):
        confirmed.append(shown)
        return True

    shell = SimpleNamespace(
        console=console,
        root_path=root,
        screen=screen,
        gateway=gateway,
        state=SimpleNamespace(mode="ask"),
        agent=SimpleNamespace(checkpoints=store),
        _model_name=lambda: "scripted-model",
        _confirmed=_confirmed,
        _run_agent=run_agent,
        _beside=lambda label: contextlib.nullcontext(),
        _count=lambda tokens, cost: None,
        confirmed=confirmed,
        store=store,
        output=lambda: console.file.getvalue(),
    )
    return shell


def project(tmp_path):
    root = tmp_path / "project"
    (root / ".anka" / "recipes").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (root / "tests" / "test_calc.py").write_text(TEST_OK, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def write(root, name, text):
    (root / ".anka" / "recipes" / f"{name}.md").write_text(text, encoding="utf-8")


def touch_recipe(check):
    return (
        "description: Make a file, then check it\ninputs: [word]\n\n"
        "## 1. Make the file\ncheck: " + check + "\ntries: 1\n\n"
        "Write the word {word} into done.txt.\n"
    )


def test_recipe_is_a_command_of_the_console():
    assert "/recipe" in COMMANDS
    assert COMMANDS["/recipe"].usage


def test_list_shows_a_menu_and_nothing_runs_without_a_choice(tmp_path):
    root = project(tmp_path)
    shutil.copy(DOCS / "review-change.md", root / ".anka" / "recipes" / "review-change.md")
    screen = Screen(menus=[None])
    shell = shell_for(root, ScriptedGateway(), screen)
    asyncio.run(recipe_console.command(shell, ""))
    assert screen.asked == [recipe_console.WHICH]
    assert shell.store.count == 0


def test_check_shows_the_plan_and_runs_nothing(tmp_path):
    root = project(tmp_path)
    shutil.copy(DOCS / "review-change.md", root / ".anka" / "recipes" / "review-change.md")
    shell = shell_for(root, ScriptedGateway(), Screen())
    asyncio.run(recipe_console.command(shell, "check review-change"))
    assert "Recipe review-change" in shell.output()
    assert shell.confirmed == []


def test_a_reader_recipe_runs_with_its_words_as_the_one_input(tmp_path):
    root = project(tmp_path)
    shutil.copy(DOCS / "review-change.md", root / ".anka" / "recipes" / "review-change.md")
    gateway = ScriptedGateway("calc.py adds.", "Right.", "All is well.")
    shell = shell_for(root, gateway, Screen())
    asyncio.run(recipe_console.command(shell, "review-change the calc change"))
    assert len(gateway.requests) == 3
    assert "is done" in shell.output()
    assert shell.confirmed and shell.confirmed[0].startswith("recipe review-change")


def test_several_inputs_are_asked_one_after_the_other(tmp_path):
    root = project(tmp_path)
    shutil.copy(DOCS / "upgrade-dependency.md", root / ".anka" / "recipes" / "up.md")
    screen = Screen(answers=["calc", "2.0"])
    gateway = ScriptedGateway("Read.", "Said.")
    shell = shell_for(
        root, gateway, screen, writes=[("calc.py", "def add(a, b):\n    return a + b\n")]
    )
    asyncio.run(recipe_console.command(shell, "up"))
    assert len(screen.asked) == 2
    assert all(recipe_console.ASK_INPUT.split("{")[0] in question for question in screen.asked)


def test_a_writer_step_is_a_turn_that_undo_can_take_back(tmp_path):
    root = project(tmp_path)
    write(root, "touch", touch_recipe(THERE))
    shell = shell_for(root, ScriptedGateway(), Screen(), writes=[("done.txt", "hi\n")])
    asyncio.run(recipe_console.command(shell, "touch hi"))
    assert "is done" in shell.output()
    assert shell.store.count == 1
    # The turn's checkpoint is the one /undo takes back: the console's own undo.
    assert shell.store.last_change() == {"id": "c1", "files": []}


def test_a_failing_check_takes_the_turns_change_back_with_its_checkpoint(tmp_path):
    root = project(tmp_path)
    write(root, "touch", touch_recipe("false"))
    shell = shell_for(root, ScriptedGateway(), Screen(), writes=[("done.txt", "hi\n")])
    asyncio.run(recipe_console.command(shell, "touch hi"))
    assert "stopped" in shell.output()
    assert shell.store.undone == ["c1"]


def test_escape_stops_the_run_and_the_steps_done_stay(tmp_path):
    root = project(tmp_path)
    write(root, "touch", touch_recipe(THERE))
    shell = shell_for(root, ScriptedGateway(), Screen())

    async def cancelled(text, mode="", typed=None, pictures=()):
        raise asyncio.CancelledError()

    shell._run_agent = cancelled
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(recipe_console.command(shell, "touch hi"))
    progress = recipes.load_progress(root, "touch")
    assert progress is not None and not progress.done


def test_continue_goes_on_from_the_first_step_not_done(tmp_path):
    root = project(tmp_path)
    shutil.copy(DOCS / "review-change.md", root / ".anka" / "recipes" / "review-change.md")
    gateway = ScriptedGateway("a", "b", "c")
    shell = shell_for(root, gateway, Screen())
    asyncio.run(recipe_console.command(shell, "review-change the change"))
    assert set(recipes.load_progress(root, "review-change").done) == {"1", "2", "3"}
    again = ScriptedGateway()
    shell.gateway = again
    asyncio.run(recipe_console.command(shell, "continue review-change"))
    assert again.requests == []  # Nothing is left to do.


def test_continue_without_a_run_says_so(tmp_path):
    root = project(tmp_path)
    shutil.copy(DOCS / "review-change.md", root / ".anka" / "recipes" / "review-change.md")
    shell = shell_for(root, ScriptedGateway(), Screen())
    with pytest.raises(RuntimeError, match="run it first"):
        asyncio.run(recipe_console.command(shell, "continue review-change"))


def test_plan_mode_refuses_a_recipe_with_writing_steps(tmp_path):
    root = project(tmp_path)
    write(root, "touch", touch_recipe(THERE))
    shell = shell_for(root, ScriptedGateway(), Screen())
    shell.state.mode = "plan"
    with pytest.raises(RuntimeError, match="plan mode"):
        asyncio.run(recipe_console.command(shell, "touch hi"))


def test_new_saves_only_after_a_yes_and_never_overwrites(tmp_path):
    root = project(tmp_path)
    recipe = "description: Read the calc module\n\n## 1. Read\nagent: reader\n\nRead calc.py.\n"
    gateway = ScriptedGateway(recipe)
    shell = shell_for(root, gateway, Screen())
    asyncio.run(recipe_console.command(shell, "new read the calc module"))
    assert any("Save the recipe" in text for text in shell.confirmed)
    saved = root / ".anka" / "recipes" / "read-the-calc-module.md"
    assert saved.read_text(encoding="utf-8") == recipe

    gateway = ScriptedGateway(recipe)
    shell = shell_for(root, gateway, Screen())
    asyncio.run(recipe_console.command(shell, "new read the calc module"))
    assert saved.read_text(encoding="utf-8") == recipe
    assert (root / ".anka" / "recipes" / "read-the-calc-module-2.md").exists()


def test_new_asks_once_more_when_the_file_is_broken(tmp_path):
    root = project(tmp_path)
    good = "description: Read calc\n\n## 1. Read\nagent: reader\n\nRead calc.py.\n"
    gateway = ScriptedGateway("this is not a recipe", good)
    shell = shell_for(root, gateway, Screen())
    asyncio.run(recipe_console.command(shell, "new read calc"))
    assert len(gateway.requests) == 2
    assert (root / ".anka" / "recipes" / "read-calc.md").read_text(encoding="utf-8") == good


def test_new_without_words_says_how_to_use_it(tmp_path):
    root = project(tmp_path)
    shell = shell_for(root, ScriptedGateway(), Screen())
    with pytest.raises(RuntimeError):
        asyncio.run(recipe_console.command(shell, "new"))


def test_a_small_model_names_only_recipes_that_the_user_named():
    from anka.cli import route

    assert route.build(("recipe", "release now"), "run the release recipe") == ("recipe", "release")
    assert route.build(("recipe", "release"), "which recipes are there?") == ("recipe", "")
    assert route.build(("recipe_new", ""), "write a recipe that builds the docs") == (
        "recipe_new",
        "write a recipe that builds the docs",
    )


def test_again_runs_only_the_failed_step_and_those_after_it(tmp_path):
    root = project(tmp_path)
    shutil.copy(DOCS / "review-change.md", root / ".anka" / "recipes" / "review-change.md")
    shell = shell_for(root, ScriptedGateway("a", "b", "c"), Screen())
    asyncio.run(recipe_console.command(shell, "review-change the change"))
    stored = recipes.load_progress(root, "review-change")
    stored.done.pop("2")
    stored.done.pop("3")
    stored.failed = "2"
    recipes.save_progress(root, stored)
    again = ScriptedGateway("b2", "c2")
    shell.gateway = again
    asyncio.run(recipe_console.command(shell, "review-change again"))
    assert len(again.requests) == 2  # Step 1 passed and is not started again.
    assert set(recipes.load_progress(root, "review-change").done) == {"1", "2", "3"}


def test_again_without_a_failed_step_says_so(tmp_path):
    root = project(tmp_path)
    shutil.copy(DOCS / "review-change.md", root / ".anka" / "recipes" / "review-change.md")
    shell = shell_for(root, ScriptedGateway("a", "b", "c"), Screen())
    asyncio.run(recipe_console.command(shell, "review-change the change"))
    again = ScriptedGateway()
    shell.gateway = again
    asyncio.run(recipe_console.command(shell, "review-change again"))
    assert again.requests == []


@pytest.mark.parametrize("answer, asked", [("again", 2), ("on", 1), ("", 0)])
def test_going_on_asks_what_becomes_of_a_failed_step(tmp_path, monkeypatch, answer, asked):
    root = project(tmp_path)
    shutil.copy(DOCS / "review-change.md", root / ".anka" / "recipes" / "review-change.md")
    shell = shell_for(root, ScriptedGateway("a", "b", "c"), Screen())
    asyncio.run(recipe_console.command(shell, "review-change the change"))
    stored = recipes.load_progress(root, "review-change")
    stored.done.pop("2")  # Step 3 was done before step 2 failed.
    stored.failed = "2"
    recipes.save_progress(root, stored)
    shown = []

    async def choose(title, options, **_more):
        shown.extend(option.value for option in options)
        return answer

    monkeypatch.setattr(shell.screen, "choose_async", choose)
    shell.gateway = ScriptedGateway("b2", "c2")
    asyncio.run(recipe_console.command(shell, "continue review-change"))
    assert shown == ["on", "again"]
    assert len(shell.gateway.requests) == asked
