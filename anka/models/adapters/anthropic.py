"""
Anka Model Adapter - Anthropic Claude
"""

import logging
import os
from typing import Any, Dict, List, Optional

from anka.models.adapters.http import post_json
from anka.models.base import ModelAdapter, ModelCapabilities, ModelResponse
from anka.protocols.messages import AnkaMessage

logger = logging.getLogger("anka.models.adapters.anthropic")


class AnthropicAdapter(ModelAdapter):
    """Adapter for Anthropic Claude API (Claude 3.5 Sonnet, Claude Opus, Claude Haiku)."""

    def __init__(
        self, model_name: str = "claude-3-5-sonnet-20241022", api_key: Optional[str] = None
    ) -> None:
        super().__init__(model_name, api_key or os.environ.get("ANTHROPIC_API_KEY"))

    def capabilities(self) -> ModelCapabilities:
        if "opus" in self.model_name:
            return ModelCapabilities(
                max_context_window=200_000,
                max_output_tokens=4096,
                input_cost_per_1m=15.0,
                output_cost_per_1m=75.0,
                speed_tier="slow",
                reasoning_score=0.98,
            )
        elif "haiku" in self.model_name:
            return ModelCapabilities(
                max_context_window=200_000,
                max_output_tokens=4096,
                input_cost_per_1m=0.25,
                output_cost_per_1m=1.25,
                speed_tier="fast",
                reasoning_score=0.75,
            )
        # Default: Claude 3.5 Sonnet
        return ModelCapabilities(
            max_context_window=200_000,
            max_output_tokens=8192,
            input_cost_per_1m=3.0,
            output_cost_per_1m=15.0,
            speed_tier="medium",
            reasoning_score=0.95,
        )

    async def complete(
        self,
        messages: List[AnkaMessage],
        system_prompt: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        timeout_seconds: float = 60.0,
    ) -> ModelResponse:
        if not self.api_key:
            raise RuntimeError("Anthropic API key is not configured")

        model_aliases = {
            "claude-3-5-sonnet": "claude-3-5-sonnet-20241022",
            "claude-3-opus": "claude-3-opus-20240229",
            "claude-3-haiku": "claude-3-haiku-20240307",
        }
        payload: Dict[str, Any] = {
            "model": model_aliases.get(self.model_name, self.model_name),
            "messages": [
                {
                    "role": (
                        "assistant" if message.role.value in {"agent", "assistant"} else "user"
                    ),
                    "content": message.content,
                }
                for message in messages
            ],
            "max_tokens": max_tokens or 2048,
            "temperature": temperature,
        }
        if system_prompt:
            payload["system"] = system_prompt
        if tools:
            payload["tools"] = tools

        result = await post_json(
            "https://api.anthropic.com/v1/messages",
            {
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            },
            payload,
            timeout=timeout_seconds,
        )
        blocks = result.get("content", [])
        content = "".join(
            block.get("text", "")
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )
        if not content:
            raise RuntimeError("Anthropic returned no text content")
        usage = result.get("usage", {})
        input_tokens = int(usage.get("input_tokens", 0))
        output_tokens = int(usage.get("output_tokens", 0))
        return ModelResponse(
            content=content,
            tokens_input=input_tokens,
            tokens_output=output_tokens,
            cost_usd=self.calculate_cost(input_tokens, output_tokens),
            model_name=self.model_name,
            finish_reason=str(result.get("stop_reason") or "stop"),
            raw_response=result,
        )
