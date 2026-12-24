"""
Anka AI Gateway - Base Abstractions & Data Transfer Objects
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from anka.protocols.messages import AnkaMessage


@dataclass
class GatewayRequest:
    """Unified request object sent to the AI Gateway."""

    prompt: str = ""
    # A whole conversation, instead of a single prompt.
    messages: List[AnkaMessage] = field(default_factory=list)
    system_prompt: Optional[str] = None
    model_name: str = "claude-sonnet-5-6"
    temperature: float = 0.2
    max_tokens: int = 2048
    stop_sequences: List[str] = field(default_factory=list)
    # Each tool is {"name", "description", "parameters": <JSON schema>}.
    tools: List[Dict[str, Any]] = field(default_factory=list)
    timeout_seconds: float = 60.0
    max_attempts: int = 3
    allow_fallbacks: bool = True
    # The folder the request is counted for; empty means the gateway's own.
    project: str = ""
    # Receives ("replaced", model) when a substitute is asked, ("start", model) per attempt, then what ``ModelAdapter.on_stream`` does.
    on_stream: Optional[Callable[[str, str], None]] = None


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
    native: Dict[str, Any] = field(default_factory=dict)
    # False when ``cost_usd`` is a guess, or 0 only because nobody named a price.
    cost_known: bool = True
