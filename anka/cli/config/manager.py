"""
Anka CLI Configuration Data Models & YAML Parser
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ModelConfig(BaseModel):
    """LLM Router configuration settings."""

    default_model: str = "claude-sonnet-5-6"
    fallback_model: str = "deepseek-v3"
    temperature: float = 0.2
    max_tokens: int = 4096


class BudgetConfig(BaseModel):
    """Default budget allocations for sessions and tasks."""

    max_usd_per_task: float = 5.0
    warning_threshold_usd: float = 4.0
    auto_stop_on_limit: bool = True


class ValidationConfig(BaseModel):
    """How generated changes are checked before they reach the workspace."""

    commands: List[str] = Field(default_factory=list)
    timeout_seconds: float = Field(default=300.0, gt=0)
    max_repairs: int = Field(default=2, ge=0, le=10)


class UIConfig(BaseModel):
    """CLI and TUI appearance settings."""

    theme: str = "anka_cyber"
    show_spinners: bool = True
    rich_markdown: bool = True


class AnkaCLIConfig(BaseModel):
    """Root configuration schema for anka.yaml."""

    profile: str = "default"
    models: ModelConfig = Field(default_factory=ModelConfig)
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    validation: ValidationConfig = Field(default_factory=ValidationConfig)
    ui: UIConfig = Field(default_factory=UIConfig)
    custom_aliases: Dict[str, str] = Field(default_factory=dict)


class ConfigManager:
    """Manages global, workspace, and local configuration loading and resolution."""

    def __init__(self, workspace_path: Optional[Path] = None) -> None:
        self.workspace_path = workspace_path or Path.cwd()
        configured_dir = os.environ.get("ANKA_CONFIG_DIR")
        config_root = Path(configured_dir).expanduser() if configured_dir else Path.home() / ".anka"
        self.global_config_path = config_root / "anka.yaml"
        self.workspace_config_path = self.workspace_path / ".anka.yaml"
        self._config: Optional[AnkaCLIConfig] = None

    def load_config(self) -> AnkaCLIConfig:
        """Load and merge configuration hierarchy (Global -> Workspace -> Env)."""
        if self._config is not None:
            return self._config

        config_dict: Dict[str, Any] = {}

        # 1. Global config
        if self.global_config_path.exists():
            config_dict.update(self._parse_yaml(self.global_config_path))

        # 2. Workspace config override
        if self.workspace_config_path.exists():
            config_dict.update(self._parse_yaml(self.workspace_config_path))

        self._config = AnkaCLIConfig.model_validate(config_dict or {})
        return self._config

    def _parse_yaml(self, path: Path) -> Dict[str, Any]:
        try:
            import yaml

            with open(path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        except Exception:
            return {}
