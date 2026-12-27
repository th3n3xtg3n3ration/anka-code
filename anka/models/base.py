# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka Model Subsystem - Base Adapters & Data Classes
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from anka.protocols.messages import AnkaMessage


@dataclass
class ModelCapabilities:
    max_context_window: int = 128_000
    max_output_tokens: int = 4096
    supports_tools: bool = True
    supports_vision: bool = False
    input_cost_per_1m: float = 3.0  # USD per 1M tokens
    output_cost_per_1m: float = 15.0  # USD per 1M tokens
    speed_tier: str = "medium"  # "fast" | "medium" | "slow"
    reasoning_score: float = 0.85  # Estimated capability [0.0, 1.0]


@dataclass
class ModelResponse:
    content: str
    tokens_input: int
    tokens_output: int
    cost_usd: float
    model_name: str
    finish_reason: str = "stop"
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    raw_response: Dict[str, Any] = field(default_factory=dict)
    # What the provider needs back verbatim: {"provider": ..., "content": ...}.
    native: Dict[str, Any] = field(default_factory=dict)
    # None: known if the provider counted the tokens, because the price is.
    cost_known: Optional[bool] = None
    # The part of ``tokens_output`` spent on thinking, where the provider says so.
    thinking_tokens: int = 0


class ModelAdapter(ABC):
    """Abstract base interface for all LLM provider adapters."""

    def __init__(self, model_name: str, api_key: Optional[str] = None) -> None:
        self.model_name = model_name
        self.api_key = api_key
        # Receives ("text" | "reasoning", fragment), and for tool calls
        # ("tool", name) followed by ("tool_input", fragment).
        self.on_stream: Optional[Callable[[str, str], None]] = None
        # "low", "medium" or "high"; empty sends nothing about it.
        self.effort = ""
        # "fast" for a model's paid fast mode, where it has one; empty is the normal speed.
        self.speed = ""
        # Whether the last request carried it, so that a refusal can be tried without.
        self.sent_effort = False
        # The JSON schema the answer must have, when the adapter can force it.
        self.schema: Optional[Dict[str, Any]] = None
        # Set when the model refused to be asked not to think, so it is not asked again.
        self.think_refused = False

    @abstractmethod
    def capabilities(self) -> ModelCapabilities:
        """Return provider capability metadata."""
        pass

    @abstractmethod
    async def complete(
        self,
        messages: List[AnkaMessage],
        system_prompt: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        timeout_seconds: float = 60.0,
    ) -> ModelResponse:
        """Execute async completion request."""
        pass

    def calculate_cost(self, tokens_input: int, tokens_output: int) -> float:
        caps = self.capabilities()
        input_cost = (tokens_input / 1_000_000.0) * caps.input_cost_per_1m
        output_cost = (tokens_output / 1_000_000.0) * caps.output_cost_per_1m
        return round(input_cost + output_cost, 6)
