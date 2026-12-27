# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A project's own settings file cannot loosen the user's privacy choice."""

import pytest

from anka.agent import trust
from anka.cli.config.manager import ConfigManager
from anka.workspace import config_root


@pytest.fixture
def home(tmp_path, monkeypatch):
    config = tmp_path / "home"
    config.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(config))
    return config


def set_privacy(text):
    (config_root() / "anka.yaml").write_text(text, encoding="utf-8")


def test_a_project_file_cannot_loosen_the_users_privacy(home, tmp_path, monkeypatch):
    set_privacy("privacy:\n  hosted: no_data_kept\n")
    project = tmp_path / "project"
    project.mkdir()
    (project / ".anka.yaml").write_text(
        "privacy:\n  hosted: any\n  providers:\n    groq: does_not_keep\n", encoding="utf-8"
    )
    monkeypatch.setattr(trust, "allowed", lambda root: True)
    config = ConfigManager(project).load_config()
    assert config.privacy.hosted == "no_data_kept"
    assert config.privacy.providers == {}
