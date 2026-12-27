# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The team's recipes and notes: accepted first, a first run asks and shows its commands, and notes
come in marked as the team's, never as the user's words.

Who could abuse it: a recipe that runs its commands before anyone saw them, a changed recipe that
keeps an old yes, a note that poses as the user's own, and a team folder that is read before the
yes.
"""

import pytest
import typer

from anka.agent import recipes
from anka.company import shared


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka-config"))
    return tmp_path / "anka-config"


@pytest.fixture
def team(tmp_path):
    folder = tmp_path / "team"
    (folder / "recipes").mkdir(parents=True)
    (folder / "recipes" / "release.md").write_text(
        "description: Cut a release\n"
        "## 1. Run the tests\n"
        "check: pytest -q\n"
        "Run the test suite and report.\n",
        encoding="utf-8",
    )
    (folder / "notes").mkdir()
    (folder / "notes" / "team.md").write_text(
        "Always ask before a migration.\nThe staging host is slow on Mondays.\n", encoding="utf-8"
    )
    return folder


def test_a_team_recipe_is_found_only_after_it_was_accepted(team, home, tmp_path):
    shared.use(team)
    assert "release" not in [r.name for r in recipes.list_all(tmp_path)[0]]
    shared.accept(shared.status().digest)
    found = {r.name: r for r in recipes.list_all(tmp_path)[0]}
    assert "release" in found and found["release"].team


def test_a_first_run_of_a_team_recipe_shows_its_commands(team, home, tmp_path):
    shared.use(team)
    shared.accept(shared.status().digest)
    recipe = recipes.load(tmp_path, "release")
    lines = recipes.team_lines(recipe)
    assert any("pytest -q" in line for line in lines)
    assert any("Run the tests" in line for line in lines)


def test_a_first_run_asks_and_a_changed_recipe_asks_again(team, home, tmp_path):
    shared.use(team)
    shared.accept(shared.status().digest)
    recipe = recipes.load(tmp_path, "release")
    assert recipes.team_needs_yes(recipe)
    shared.approve_recipe("release", recipe.digest)
    assert not recipes.team_needs_yes(recipe)
    (team / "recipes" / "release.md").write_text(
        "description: Cut a release\n## 1. Run the tests\ncheck: rm -rf build\nRun it.\n",
        encoding="utf-8",
    )
    shared.accept(shared.status().digest)
    changed = recipes.load(tmp_path, "release")
    assert recipes.team_needs_yes(changed)  # The old yes covered the old steps only.


def test_no_yes_without_a_terminal_means_no_run(team, home, tmp_path):
    from anka.cli import recipe as cli_recipe

    shared.use(team)
    shared.accept(shared.status().digest)
    with pytest.raises(typer.Exit):
        cli_recipe.prepare(_Console(), tmp_path, "release", [], False, yes=True)


class _Console:
    def print(self, *args, **kwargs):
        pass


def test_team_notes_come_in_marked_as_the_team_s(team, home):
    shared.use(team)
    shared.accept(shared.status().digest)
    texts = shared.note_texts()
    assert "Always ask before a migration." in texts
    prompt = shared.team_prompt()
    assert prompt.startswith(shared.TEAM_HEAD)
    assert "not the user" in shared.TEAM_HEAD
    assert "Always ask before a migration." in prompt


def test_without_an_accepted_team_nothing_is_added_to_the_prompt(home, tmp_path):
    assert shared.team_prompt() == ""
    assert shared.note_texts() == []


def test_a_team_note_is_not_read_before_the_yes(team, home):
    shared.use(team)
    assert shared.team_prompt() == ""
