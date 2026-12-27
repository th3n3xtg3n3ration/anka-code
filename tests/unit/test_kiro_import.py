# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""anka import kiro: servers of the user's Kiro file, shown first, keys never copied."""

import json

import pytest
from typer.testing import CliRunner

from anka.cli import kiro_import
from anka.cli import settings as file_settings
from anka.cli.config.manager import AnkaCLIConfig
from anka.cli.main import app


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = tmp_path / "home"
    (folder / ".kiro" / "settings").mkdir(parents=True)
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    return folder


def write_kiro(home, data):
    text = data if isinstance(data, str) else json.dumps(data)
    (home / ".kiro" / "settings" / "mcp.json").write_text(text, encoding="utf-8")


GOOD = {
    "mcpServers": {
        "docs": {"command": "uvx", "args": ["docs-server"]},
        "remote": {"url": "https://example.com/mcp"},
    }
}


def test_no_kiro_file_means_nothing_to_import(home):
    plan = kiro_import.read(home, home)
    assert plan.drafts == [] and plan.skipped == []


def test_each_server_of_the_file_becomes_a_draft(home):
    write_kiro(home, GOOD)
    plan = kiro_import.read(home, home)
    assert sorted(draft.name for draft in plan.drafts) == ["docs", "remote"]
    assert plan.skipped == []


def test_a_key_in_the_environment_is_left_out_and_never_copied(home):
    write_kiro(
        home,
        {
            "mcpServers": {
                "api": {"command": "srv", "env": {"API_KEY": "sk-ant-api03-SECRETVALUE1"}}
            }
        },
    )
    plan = kiro_import.read(home, home)
    assert plan.drafts == []
    assert len(plan.skipped) == 1 and plan.skipped[0].startswith("api:")
    assert "SECRETVALUE" not in " ".join(plan.skipped)


def test_an_unknown_field_is_named_and_the_rest_still_comes(home):
    write_kiro(
        home,
        {"mcpServers": {"odd": {"command": "x", "disabled": True}, "fine": {"command": "y"}}},
    )
    plan = kiro_import.read(home, home)
    assert [draft.name for draft in plan.drafts] == ["fine"]
    assert any(item.startswith("odd:") for item in plan.skipped)


@pytest.mark.parametrize(
    "text",
    ["{not json", '{"mcpServers": []}', '["list"]', "{}"],
)
def test_a_broken_file_is_reported_not_crashed_on(home, text):
    write_kiro(home, text)
    plan = kiro_import.read(home, home)
    assert plan.drafts == []
    assert len(plan.skipped) == 1


def test_a_hostile_server_name_is_refused(home):
    write_kiro(home, {"mcpServers": {"../../escape": {"command": "x"}}})
    plan = kiro_import.read(home, home)
    assert plan.drafts == []


def test_take_adds_new_servers_and_keeps_the_rest_of_the_file(home, tmp_path):
    settings_path = tmp_path / "anka" / "anka.yaml"
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text("stay_awake: false\n", encoding="utf-8")
    write_kiro(home, GOOD)
    plan = kiro_import.read(home, home)
    added, left = kiro_import.take(plan, settings_path, [])
    assert added == ["docs", "remote"] and left == []
    text = settings_path.read_text(encoding="utf-8")
    assert "stay_awake: false" in text
    AnkaCLIConfig.model_validate(__import__("yaml").safe_load(text))


def test_a_server_already_in_anka_is_left_alone(home, tmp_path):
    settings_path = tmp_path / "anka" / "anka.yaml"
    settings_path.parent.mkdir(parents=True)
    write_kiro(home, GOOD)
    plan = kiro_import.read(home, home)
    added, left = kiro_import.take(plan, settings_path, ["docs"])
    assert added == ["remote"]
    assert left and left[0].startswith("docs:")


def test_an_interrupted_write_keeps_the_old_settings(home, tmp_path, monkeypatch):
    settings_path = tmp_path / "anka" / "anka.yaml"
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text("stay_awake: false\n", encoding="utf-8")
    write_kiro(home, GOOD)
    plan = kiro_import.read(home, home)

    def broken(path, text):
        raise OSError("disk full")

    monkeypatch.setattr(file_settings, "write_text", broken)
    with pytest.raises(OSError):
        kiro_import.take(plan, settings_path, [])
    assert settings_path.read_text(encoding="utf-8") == "stay_awake: false\n"


def test_the_command_shows_then_imports_with_yes(home, tmp_path):
    write_kiro(home, GOOD)
    result = CliRunner().invoke(app, ["import", "kiro", "--from", str(home), "--yes"])
    assert result.exit_code == 0, result.output
    assert "Imported docs." in result.output
    assert "docs:" in result.output  # Every server is shown.
    settings_text = (tmp_path / "anka" / "anka.yaml").read_text(encoding="utf-8")
    assert "docs" in settings_text and "remote" in settings_text


def test_the_command_asks_and_changes_nothing_when_refused(home, tmp_path):
    write_kiro(home, GOOD)
    result = CliRunner().invoke(app, ["import", "kiro", "--from", str(home)], input="n\n")
    assert result.exit_code == 0
    assert "Nothing was imported." in result.output
    assert not (tmp_path / "anka" / "anka.yaml").exists()


def test_only_kiro_can_be_imported_for_now(home):
    result = CliRunner().invoke(app, ["import", "claude", "--from", str(home)])
    assert result.exit_code == 2
