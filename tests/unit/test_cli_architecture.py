"""
Unit Tests for Phase 1 CLI Architecture Redesign
"""

import pytest
from pathlib import Path
from anka.cli.config import ConfigManager, AnkaCLIConfig
from anka.cli.themes import ThemeEngine, CYBER_THEME
from anka.cli.context import WorkspaceDetector, WorkspaceContext
from anka.cli.intent import NaturalLanguageIntentClassifier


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


def test_intent_classifier():
    classifier = NaturalLanguageIntentClassifier()
    res = classifier.classify("Fix all lint errors in the project")
    assert res.command_group == "fix"
    assert res.confidence > 0.8
