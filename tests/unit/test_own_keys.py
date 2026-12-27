# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The keys of the console that the user may change: checked at start, /keys, and used by the box."""

from io import StringIO
from types import SimpleNamespace

import pytest
from prompt_toolkit.keys import Keys
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.cli import keys_console, status_line
from anka.cli.config.manager import AnkaCLIConfig, ConfigManager
from anka.cli.ui.composer import ComposerState, TerminalComposer


def test_a_usable_key_replaces_the_default():
    found = keys_console.resolve({"newline": "ctrl+k"})
    assert found.own == {"newline": "c-k"}
    assert found.notes == []
    assert keys_console.key_for(found.own, "newline") == "c-k"
    assert keys_console.key_for(found.own, "search") == "c-r"


def test_bad_keys_and_unknown_actions_keep_the_default_and_are_told():
    found = keys_console.resolve(
        {"newline": "ctrl+escape", "nonsense": "ctrl+k", "search": "esc", "draft": "ctrl+x"}
    )
    assert found.own == {"draft": "c-x"}
    assert len(found.notes) == 3
    assert "newline" in found.notes[0] and "keeps Ctrl+J" in found.notes[0]
    assert "nonsense" in found.notes[1]
    assert "keeps Ctrl+R" in found.notes[2]


def test_esc_and_ctrl_c_cannot_be_taken_and_the_stop_key_is_extra():
    found = keys_console.resolve({"clear": "ctrl+c", "stop": "ctrl+k"})
    assert found.own == {"stop": "c-k"}
    assert "clear" in found.notes[0] and "keeps Ctrl+L" in found.notes[0]


def test_a_key_used_twice_is_refused_for_the_second_action():
    found = keys_console.resolve({"newline": "ctrl+r"})  # Ctrl+R is search's default.
    assert found.own == {}
    assert "already used by search" in found.notes[0]


def test_a_bad_shape_keeps_every_default():
    found = keys_console.resolve(["newline"])
    assert found.own == {}
    assert len(found.notes) == 1


def test_the_box_uses_the_user_key_for_newline(tmp_path):
    state = ComposerState(workspace_name="p", git_branch="", model_name="m", max_budget_usd=1)
    console = Console(file=StringIO(), width=80)
    box = TerminalComposer(
        state, tmp_path, console, keys={"newline": "c-k"}, prompt_output=DummyOutput()
    )
    bindings = box._bindings()
    assert bindings.get_bindings_for_keys((Keys.ControlK,))
    # A terminal sends Ctrl+J for a line feed: it must never send the request.
    assert bindings.get_bindings_for_keys((Keys.ControlJ,))


def test_bad_shapes_of_the_settings_do_not_stop_the_config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "anka.yaml").write_text(
        "keys: [newline]\nstatus_line: model\nstyle: 3\n"
    )
    cfg = ConfigManager(workspace_path=tmp_path).load_config()
    assert keys_console.resolve(cfg.keys).own == {}
    assert status_line.resolve(cfg.status_line).fields is None
    assert keys_console.resolve(cfg.keys).notes and status_line.resolve(cfg.status_line).notes


def test_only_the_users_own_settings_count(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    project = tmp_path / "project"
    project.mkdir()
    (project / ".anka.yaml").write_text("keys:\n  newline: ctrl+k\nstatus_line: [model]\n")
    monkeypatch.setattr("anka.agent.trust.allowed", lambda root: True)
    cfg = ConfigManager(workspace_path=project).load_config()
    assert not cfg.keys
    assert cfg.status_line is None
    assert AnkaCLIConfig().keys is None


def test_keys_command_shows_the_keys_and_their_source(tmp_path):
    lines = []
    console = SimpleNamespace(print=lambda *parts, **_kw: lines.append(str(parts[0])))
    shell = SimpleNamespace(
        screen=SimpleNamespace(keys={"newline": "c-k"}), console=console, key_notes=["x note"]
    )
    keys_console.command(shell, "")
    text = "\n".join(lines)
    assert "Ctrl+K" in text and "your setting" in text
    assert "Ctrl+R" in text and "default" in text
    assert "Esc and Ctrl+C always stop Anka" in text
    assert "x note" in text


@pytest.mark.parametrize("key", ["ctrl+m", "ctrl+i", "ctrl+h", "ctrl+c", "shift+tab"])
def test_enter_tab_backspace_and_the_stop_key_are_not_free(key):
    found = keys_console.resolve({"draft": key})
    assert found.own == {} and len(found.notes) == 1


def test_two_actions_can_swap_their_keys_in_any_order():
    for setting in (
        {"draft": "ctrl+r", "search": "ctrl+s"},
        {"search": "ctrl+s", "draft": "ctrl+r"},
    ):
        found = keys_console.resolve(setting)
        assert found.own == {"draft": "c-r", "search": "c-s"} and found.notes == []


def test_a_key_that_went_back_to_its_default_is_not_given_twice():
    found = keys_console.resolve({"search": "ctrl+m", "draft": "ctrl+r"})
    assert found.own == {} and len(found.notes) == 2
