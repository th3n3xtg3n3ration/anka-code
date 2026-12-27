# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka AI Gateway - Base Abstractions & Data Transfer Objects
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from anka.protocols.messages import AnkaMessage

# How hard a model may think. Each adapter says it the way its provider expects.
EFFORTS = ("low", "medium", "high")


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
    # False when the caller asks differently after an empty reply, instead of the same again.
    retry_empty: bool = True
    # Another model may cost money, so whoever wants one to step in has to say so.
    allow_fallbacks: bool = False
    # The folder the request is counted for; empty means the gateway's own.
    project: str = ""
    # One of EFFORTS; empty sends nothing about it, and the model decides.
    effort: str = ""
    # "fast" asks for a model's paid fast mode; empty is the normal speed.
    speed: str = ""
    # The shape of the answer, as a JSON schema; only the Ollama adapter forces it.
    schema: Optional[Dict[str, Any]] = None
    # Receives ("replaced", model) when a substitute is asked, ("start", model) per attempt, then what ``ModelAdapter.on_stream`` does.
    # ("no_effort", model) follows the answer of a model that refused the effort setting.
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
    # The part of ``completion_tokens`` spent on thinking, where the provider says so.
    thinking_tokens: int = 0
