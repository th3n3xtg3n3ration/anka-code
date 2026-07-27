"""
Anka AI Kernel - System Configuration Parser
"""

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class ModelConfig:
    default_model: str = "claude-3-5-sonnet"
    fallback_chain: List[str] = field(
        default_factory=lambda: ["gpt-4o-mini", "deepseek-v3", "qwen-2.5-coder"]
    )
    temperature: float = 0.2
    max_output_tokens: int = 4096


@dataclass
class KernelSettings:
    max_concurrent_agents: int = 20
    default_budget_usd: float = 5.0
    default_max_tokens: int = 100_000
    checkpoint_interval_steps: int = 25


@dataclass
class AnkaConfig:
    kernel: KernelSettings = field(default_factory=KernelSettings)
    models: ModelConfig = field(default_factory=ModelConfig)

    @classmethod
    def load_from_env(cls) -> "AnkaConfig":
        config = cls()
        if "ANKA_MAX_AGENTS" in os.environ:
            config.kernel.max_concurrent_agents = int(os.environ["ANKA_MAX_AGENTS"])
        if "ANKA_DEFAULT_BUDGET_USD" in os.environ:
            config.kernel.default_budget_usd = float(os.environ["ANKA_DEFAULT_BUDGET_USD"])
        if "ANKA_DEFAULT_MODEL" in os.environ:
            config.models.default_model = os.environ["ANKA_DEFAULT_MODEL"]
        return config
