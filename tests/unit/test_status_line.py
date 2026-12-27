# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The fields of the line under the box, and /statusline which picks them."""

import asyncio
from types import SimpleNamespace

import pytest

from anka.cli import status_line
from anka.cli.config.manager import ConfigManager

STATE = SimpleNamespace(
    mode="ask", model_name="gpt-x", git_branch="main", cost_usd=0.5, context=0.42
)


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))


def test_no_setting_means_the_default_line():
    assert status_line.resolve(None).fields is None


def test_known_fields_keep_their_order_and_unknown_ones_are_told_once():
    found = status_line.resolve(["model", "mode", "model", "weather", "cost"])
    assert found.fields == ["model", "cost"]
    assert (
        len(found.notes) == 1
        and "weather, mode" not in found.notes[0]
        and "weather" in found.notes[0]
    )


def test_a_setting_that_is_not_a_list_is_told_and_the_default_stays():
    found = status_line.resolve("model")
    assert found.fields is None and len(found.notes) == 1


def test_the_text_shows_the_chosen_values_in_order():
    shown = status_line.values(STATE, ["branch", "cost", "context"])
    assert shown == ["main", "$0.50", "42% context"]


class FakeScreen:
    def __init__(self, answers, fields=None):
        self.state = STATE
        self.status_fields = fields
        self.answers = list(answers)
        self.asked = []

    async def choose_async(self, title, options):
        self.asked.append([option.value for option in options])
        return self.answers.pop(0)


class FakeShell:
    def __init__(self, screen, path):
        self.screen = screen
        self.config_mgr = ConfigManager(workspace_path=path)
        self.reloaded = []

    def _reload_settings(self, key):
        self.reloaded.append(key)


def test_statusline_keeps_the_picked_fields_only_after_a_yes(tmp_path):
    screen = FakeScreen(["branch", "cost", "done", "yes"])
    shell = FakeShell(screen, tmp_path)
    asyncio.run(status_line.command(shell, ""))
    written = ConfigManager(workspace_path=tmp_path).global_config_path.read_text()
    assert "status_line" in written and "model" in written and "cost" in written
    assert screen.status_fields == ["model", "branch", "cost"]
    assert shell.reloaded == ["status_line"]


def test_statusline_saves_nothing_without_a_yes(tmp_path):
    screen = FakeScreen(["cost", "done", "no"])
    shell = FakeShell(screen, tmp_path)
    asyncio.run(status_line.command(shell, ""))
    assert not ConfigManager(workspace_path=tmp_path).global_config_path.exists()
    assert screen.status_fields is None


def test_statusline_menu_shows_every_field_with_its_value(tmp_path):
    screen = FakeScreen([None])
    asyncio.run(status_line.command(FakeShell(screen, tmp_path), ""))
    assert screen.asked[0] == [*status_line.FIELDS, "done"]


def test_statusline_takes_no_words(tmp_path):
    with pytest.raises(RuntimeError):
        asyncio.run(status_line.command(FakeShell(FakeScreen([]), tmp_path), "model"))


def test_the_saved_setting_is_a_list(tmp_path):
    screen = FakeScreen(["branch", "done", "yes"])
    asyncio.run(status_line.command(FakeShell(screen, tmp_path), ""))
    path = ConfigManager(workspace_path=tmp_path).global_config_path
    assert "branch" in path.read_text()
