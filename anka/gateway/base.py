"""
Anka AI Gateway - Base Abstractions & Data Transfer Objects
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import AsyncGenerator, Dict, List, Optional, Any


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


class BaseAIGatewayProvider(ABC):
    """Abstract Base Class for all AI Gateway Provider Adapters."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return provider identifier string (e.g. 'anthropic', 'openai')."""
        pass

    @abstractmethod
    async def generate(self, request: GatewayRequest) -> GatewayResponse:
        """Generate complete response asynchronously."""
        pass

    @abstractmethod
    async def generate_stream(self, request: GatewayRequest) -> AsyncGenerator[str, None]:
        """Stream token chunks asynchronously."""
        yield ""  # Abstract placeholder
