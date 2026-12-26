# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""CLI configuration and workspace detection tests."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from anka import __version__
from anka.cli.config import AnkaCLIConfig, ConfigManager
from anka.cli.context import WorkspaceContext, WorkspaceDetector
from anka.cli.main import app


def test_config_manager():
    mgr = ConfigManager()
    cfg = mgr.load_config()
    assert isinstance(cfg, AnkaCLIConfig)
    assert cfg.budget.max_usd_per_task == 5.0


def test_workspace_detector():
    detector = WorkspaceDetector(target_dir=Path.cwd())
    ctx = detector.detect()
    assert isinstance(ctx, WorkspaceContext)
    assert ctx.primary_language == "Python"


@pytest.mark.parametrize(
    "command, expected",
    [
        (["--version"], f"Anka Code {__version__}"),
        (["config"], "none (run `anka login`)"),
        (["status"], "0 queued, 0 running"),
        (["queue", "list"], "No tasks have been queued"),
        (["doctor"], "Workspace"),
    ],
)
def test_inspection_commands(command, expected, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    result = CliRunner().invoke(app, command)
    assert result.exit_code == 0, result.output
    assert expected in result.output
