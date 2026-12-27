# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/config KEY VALUE, /config undo, `anka config set`: one value of the user's own file, checked."""

import asyncio

import pytest
import yaml
from typer.testing import CliRunner

from anka.cli import settings
from anka.cli.main import app
from tests.unit.test_say_it import shell  # noqa: F401  (the console fixture)

# ruff: noqa: F811


@pytest.fixture
def own_file(shell, tmp_path):
    """The shell writes the user's file in a folder of the test, never the real one."""
    path = tmp_path / "anka.yaml"
    shell.config_mgr.global_config_path = path
    return path


def test_a_value_is_written_and_the_old_one_is_shown(shell, own_file, monkeypatch):
    shown = []
    monkeypatch.setattr(shell.console, "print", lambda *args, **kwargs: shown.append(args))
    asyncio.run(shell._command_config("budget.max_usd_per_task 2.5"))
    assert yaml.safe_load(own_file.read_text(encoding="utf-8")) == {
        "budget": {"max_usd_per_task": 2.5}
    }
    assert "5.0" in str(shown[0][0]) and "2.5" in str(shown[0][0])


def test_undo_puts_the_files_exact_old_text_back(shell, own_file):
    original = "budget:\n    max_usd_per_task:   4\n"
    own_file.write_text(original, encoding="utf-8")
    asyncio.run(shell._command_config("budget.max_usd_per_task 2.5"))
    asyncio.run(shell._command_config("undo"))
    assert own_file.read_text(encoding="utf-8") == original
    with pytest.raises(RuntimeError, match="Nothing to undo"):
        asyncio.run(shell._command_config("undo"))


def test_undo_refuses_when_the_file_changed_since(shell, own_file):
    asyncio.run(shell._command_config("budget.max_usd_per_task 2"))
    own_file.write_text("budget:\n  max_usd_per_task: 3\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed since"):
        asyncio.run(shell._command_config("undo"))
    assert own_file.read_text(encoding="utf-8") == "budget:\n  max_usd_per_task: 3\n"


def test_a_running_console_uses_budget_and_effort_at_once(shell, own_file):
    asyncio.run(shell._command_config("budget.max_usd_per_task 2"))
    assert shell.cfg.budget.max_usd_per_task == 2
    assert shell.agent.max_budget_usd == 2
    asyncio.run(shell._command_config("effort low"))
    assert shell.effort == "low" and shell.agent.effort == "low"


def test_a_setting_the_console_reads_at_start_says_so(shell, own_file, monkeypatch):
    shown = []
    monkeypatch.setattr(shell.console, "print", lambda *args, **kwargs: shown.append(args))
    asyncio.run(shell._command_config("notify desktop"))
    assert "next start" in str(shown[-1][0])
    assert (
        shell.cfg.notify == "desktop"
    )  # Read from the file again; the console uses it next start.


def test_an_unknown_key_names_the_nearest_ones(shell, own_file):
    with pytest.raises(RuntimeError, match="budget.max_usd_per_task"):
        asyncio.run(shell._command_config("budget.max_usd 3"))
    assert not own_file.exists()


def test_a_value_the_schema_refuses_is_not_written(shell, own_file):
    own_file.write_text("notify: bell\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not valid for notify"):
        asyncio.run(shell._command_config("notify loud"))
    assert own_file.read_text(encoding="utf-8") == "notify: bell\n"


def test_a_file_with_comments_is_not_written_again(shell, own_file):
    own_file.write_text("# my budget\nbudget:\n  max_usd_per_task: 4\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="has comments"):
        asyncio.run(shell._command_config("budget.max_usd_per_task 2"))
    assert "# my budget" in own_file.read_text(encoding="utf-8")


def test_endpoints_and_keys_are_not_written_here(shell, own_file):
    with pytest.raises(RuntimeError, match="written by hand"):
        settings.check_key("endpoints")
    assert not own_file.exists()


def test_a_setting_that_weakens_a_guard_asks_first(shell, own_file):
    shell.answer = ""  # No is the default: nothing changes.
    asyncio.run(shell._command_config("sandbox.unattended true"))
    assert not own_file.exists()
    title, options = shell.questions[0]
    assert "Unattended runs" in title and options

    shell.answer = "yes"
    asyncio.run(shell._command_config("sandbox.unattended true"))
    assert yaml.safe_load(own_file.read_text(encoding="utf-8")) == {"sandbox": {"unattended": True}}


def test_the_project_file_is_never_written(shell, own_file):
    asyncio.run(shell._command_config("budget.max_usd_per_task 2"))
    assert not (shell.root_path / ".anka.yaml").exists()


def test_the_terminal_sets_and_shows_a_value(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    runner = CliRunner()
    result = runner.invoke(app, ["config", "set", "budget.max_usd_per_task", "2"])
    assert result.exit_code == 0, result.output
    assert yaml.safe_load((tmp_path / "anka.yaml").read_text(encoding="utf-8")) == {
        "budget": {"max_usd_per_task": 2}
    }
    shown = runner.invoke(app, ["config", "budget.max_usd_per_task"])
    assert "budget.max_usd_per_task: 2" in shown.output


def test_the_terminal_asks_before_a_guard_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    result = CliRunner().invoke(app, ["config", "set", "sandbox.unattended", "true"], input="n\n")
    assert result.exit_code == 1
    assert not (tmp_path / "anka.yaml").exists()


def test_a_command_that_anka_runs_asks_first(shell, own_file):
    shell.answer = ""
    asyncio.run(shell._command_config("lint {}"))
    assert not own_file.exists()
    assert "start these programs" in shell.questions[0][0]


def test_every_setting_is_either_harmless_or_asked_about():
    # A new setting must be placed in one list by its author: this fails when it is in neither.
    covered = settings.HARMLESS | set(settings.LOWER) | set(settings.ASKS) | set(settings.BY_HAND)
    assert set(settings.leaves()) - covered == set()
    assert (set(settings.LOWER) | set(settings.ASKS)).isdisjoint(settings.HARMLESS)


def test_a_harmless_setting_is_not_asked_about(tmp_path):
    change, _raw, _updated = settings.plan(tmp_path / "anka.yaml", "notify", "desktop")
    assert change.question == ""


def test_a_budget_going_up_asks_and_going_down_does_not(tmp_path):
    path = tmp_path / "anka.yaml"
    up, _raw, _updated = settings.plan(path, "budget.max_usd_per_task", "9")
    assert "dollars" in up.question
    down, _raw, _updated = settings.plan(path, "budget.max_usd_per_task", "2")
    assert down.question == ""


def test_a_program_anka_starts_asks_with_what_it_allows(tmp_path):
    change, _raw, _updated = settings.plan(tmp_path / "anka.yaml", "lint", "{}")
    assert "start these programs" in change.question
