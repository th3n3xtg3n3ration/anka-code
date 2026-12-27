# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Experiments: off until turned on, named in /config, and a misspelt name is refused."""

import pytest
from typer.testing import CliRunner

from anka.cli import experiments, settings
from anka.cli.config.manager import AnkaCLIConfig, ConfigError, ConfigManager, ExperimentsConfig
from anka.cli.main import app


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = tmp_path / "anka"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    return folder


def test_no_experiment_is_in_progress_and_none_is_on():
    config = AnkaCLIConfig()
    assert experiments.rows(config) == []
    assert experiments.enabled(config, "anything") is False


def test_the_real_class_has_no_switch_on_by_default():
    assert ExperimentsConfig().model_dump() == {}
    assert AnkaCLIConfig().experiments.model_dump() == {}


def test_a_switch_that_is_not_registered_is_refused_by_name():
    with pytest.raises(settings.SettingsError):
        settings.check_key("experiments.talk_fast")


def test_a_saved_switch_that_does_not_exist_is_refused_when_loading(home):
    (home / "anka.yaml").write_text("experiments:\n  talk_fast: true\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        ConfigManager().load_config()


def test_the_command_says_none_is_in_progress(home):
    result = CliRunner().invoke(app, ["experiments"])
    assert result.exit_code == 0, result.output
    assert "There are no experiments in progress now" in result.output


def test_a_broken_settings_file_is_a_failure_not_a_crash(home):
    (home / "anka.yaml").write_text("experiments: [unclosed\n", encoding="utf-8")
    result = CliRunner().invoke(app, ["experiments"])
    assert result.exit_code != 0
