"""
Anka AI Gateway - Base Abstractions & Data Transfer Objects
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class GatewayRequest:
    """Unified request object sent to the AI Gateway."""

    prompt: str
    system_prompt: Optional[str] = None
    model_name: str = "claude-3-5-sonnet"
    temperature: float = 0.2
    max_tokens: int = 2048
    stop_sequences: List[str] = field(default_factory=list)
    tools: List[Dict[str, Any]] = field(default_factory=list)
    timeout_seconds: float = 60.0
    max_attempts: int = 3
    allow_fallbacks: bool = True


@dataclass
class GatewayResponse:
    """Unified response object returned by the AI Gateway."""

    text: str
    model_name: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    finish_reason: str = "stop"
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
