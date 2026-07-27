"""CLI configuration, theme, and workspace detection tests."""

from pathlib import Path

from anka.cli.config import AnkaCLIConfig, ConfigManager
from anka.cli.context import WorkspaceContext, WorkspaceDetector
from anka.cli.themes import CYBER_THEME, ThemeEngine


def test_config_manager():
    mgr = ConfigManager()
    cfg = mgr.load_config()
    assert isinstance(cfg, AnkaCLIConfig)
    assert cfg.models.default_model == "claude-3-5-sonnet"


def test_theme_engine():
    engine = ThemeEngine("anka_cyber")
    assert engine.palette.name == "anka_cyber"
    assert engine.palette.primary == CYBER_THEME.primary


def test_workspace_detector():
    detector = WorkspaceDetector(target_dir=Path.cwd())
    ctx = detector.detect()
    assert isinstance(ctx, WorkspaceContext)
    assert ctx.primary_language == "Python"
