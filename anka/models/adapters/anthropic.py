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


MIN_OUTPUT_TOKENS = 16_000

# Names accepted by earlier Anka releases; the API no longer serves them.
RETIRED_MODELS = {
    "claude-3-5-sonnet": "claude-sonnet-5-6",
    "claude-3-opus": "claude-opus-5-6",
    "claude-3-haiku": "claude-haiku-5-5",
}


class AnthropicAdapter(ModelAdapter):
    """Adapter for Anthropic Claude API (Claude Sonnet, Opus, and Haiku)."""

    def __init__(
        self, model_name: str = "claude-sonnet-5-6", api_key: Optional[str] = None
    ) -> None:
        super().__init__(model_name, api_key or os.environ.get("ANTHROPIC_API_KEY"))

    def capabilities(self) -> ModelCapabilities:
        if "opus" in self.model_name:
            input_cost, output_cost, speed, score = 4.0, 20.0, "medium", 0.98
        elif "haiku" in self.model_name:
            input_cost, output_cost, speed, score = 0.1, 0.5, "fast", 0.85
        else:
            input_cost, output_cost, speed, score = 2.0, 10.0, "fast", 0.95
        return ModelCapabilities(
            max_context_window=1_000_000,
            max_output_tokens=128_000,
            input_cost_per_1m=input_cost,
            output_cost_per_1m=output_cost,
            speed_tier=speed,
            reasoning_score=score,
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

        payload: Dict[str, Any] = {
            "model": RETIRED_MODELS.get(self.model_name, self.model_name),
            "messages": [
                {
                    "role": (
                        "assistant" if message.role.value in {"agent", "assistant"} else "user"
                    ),
                    "content": message.content,
                }
                for message in messages
            ],
            # Thinking is always on and counts toward this limit, so a small value
            # can end the turn before any text. Sampling parameters are rejected.
            "max_tokens": max(max_tokens or 0, MIN_OUTPUT_TOKENS),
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
        if result.get("stop_reason") == "refusal":
            raise RuntimeError("Anthropic declined this request (stop_reason: refusal)")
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
