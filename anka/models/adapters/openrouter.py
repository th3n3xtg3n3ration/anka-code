"""
Anka Model Adapter - OpenRouter API (Access to 200+ Open & Closed LLMs)
"""

import logging
import os
from typing import Any, Dict, List, Optional

from anka.models.adapters.http import post_json
from anka.models.base import ModelAdapter, ModelCapabilities, ModelResponse
from anka.protocols.messages import AnkaMessage

logger = logging.getLogger("anka.models.adapters.openrouter")


class OpenRouterAdapter(ModelAdapter):
    """Adapter for OpenRouter Unified API (https://openrouter.ai/api/v1)."""

    def __init__(self, model_name: str = "openrouter/auto", api_key: Optional[str] = None) -> None:
        raw_key = api_key or os.environ.get("OPENROUTER_API_KEY") or ""
        super().__init__(model_name, raw_key.strip())
        self.api_url = "https://openrouter.ai/api/v1/chat/completions"

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            max_context_window=200_000,
            max_output_tokens=8192,
            input_cost_per_1m=3.0,
            output_cost_per_1m=15.0,
            speed_tier="fast",
            reasoning_score=0.95,
        )

    async def complete(
        self,
        messages: List[AnkaMessage],
        system_prompt: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> ModelResponse:
        """Execute OpenRouter API request."""
        if not self.api_key:
            raise RuntimeError("OpenRouter API key is not configured")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "HTTP-Referer": "https://github.com/anka-aios",
            "X-Title": "Anka AIOS",
            "Content-Type": "application/json",
            "User-Agent": "AnkaAIOS/1.0",
        }

        payload_messages = []
        if system_prompt:
            payload_messages.append({"role": "system", "content": system_prompt})
        for msg in messages:
            payload_messages.append({"role": msg.role.value, "content": msg.content})

        model_id = self.model_name
        if model_id == "claude-3-5-sonnet":
            model_id = "anthropic/claude-3.5-sonnet:beta"

        payload = {
            "model": model_id,
            "messages": payload_messages,
            "temperature": temperature,
            "max_tokens": max_tokens or 2048,
        }

        result = await post_json(self.api_url, headers, payload)
        choices = result.get("choices", [])
        if not choices or not isinstance(choices[0], dict):
            raise RuntimeError("OpenRouter returned no completion choices")
        choice = choices[0].get("message", {}).get("content", "")
        if not isinstance(choice, str) or not choice:
            raise RuntimeError("OpenRouter returned no text content")
        usage = result.get("usage", {})
        input_tokens = int(usage.get("prompt_tokens", 0))
        output_tokens = int(usage.get("completion_tokens", 0))
        return ModelResponse(
            content=choice,
            tokens_input=input_tokens,
            tokens_output=output_tokens,
            cost_usd=self.calculate_cost(input_tokens, output_tokens),
            model_name=self.model_name,
            finish_reason=str(choices[0].get("finish_reason") or "stop"),
            raw_response=result,
        )
