"""
Anka Model Adapter - OpenAI (GPT-4o, GPT-4o-mini, o3)
"""

import logging
import os
from typing import Any, Dict, List, Optional

from anka.models.adapters.chat_format import chat_messages, chat_tools, read_tool_calls
from anka.models.adapters.http import post_json, stream_chat_completion
from anka.models.base import ModelAdapter, ModelCapabilities, ModelResponse
from anka.protocols.messages import AnkaMessage

logger = logging.getLogger("anka.models.adapters.openai")


class OpenAIAdapter(ModelAdapter):
    """Adapter for OpenAI API (GPT-4o, GPT-4o-mini, o3)."""

    label = "OpenAI"
    api_url = "https://api.openai.com/v1/chat/completions"
    needs_key = True

    def __init__(self, model_name: str = "gpt-4o", api_key: Optional[str] = None) -> None:
        super().__init__(model_name, api_key or os.environ.get("OPENAI_API_KEY"))

    def headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    def capabilities(self) -> ModelCapabilities:
        if "mini" in self.model_name:
            return ModelCapabilities(
                max_context_window=128_000,
                max_output_tokens=16_384,
                input_cost_per_1m=0.15,
                output_cost_per_1m=0.60,
                speed_tier="fast",
                reasoning_score=0.80,
            )
        elif "o3" in self.model_name or "o1" in self.model_name:
            return ModelCapabilities(
                max_context_window=200_000,
                max_output_tokens=100_000,
                input_cost_per_1m=15.0,
                output_cost_per_1m=60.0,
                speed_tier="slow",
                reasoning_score=0.99,
            )
        # Default: GPT-4o
        return ModelCapabilities(
            max_context_window=128_000,
            max_output_tokens=16_384,
            input_cost_per_1m=2.50,
            output_cost_per_1m=10.00,
            speed_tier="medium",
            reasoning_score=0.92,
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
        if self.needs_key and not self.api_key:
            raise RuntimeError("OpenAI API key is not configured")

        payload_messages = chat_messages(messages, system_prompt)

        payload: Dict[str, Any] = {
            "model": self.model_name,
            "messages": payload_messages,
            "max_tokens": max_tokens or 2048,
        }
        if not self.model_name.startswith(("o1", "o3")):
            payload["temperature"] = temperature
        if tools:
            payload["tools"] = chat_tools(tools)

        if self.on_stream is not None:
            result = await stream_chat_completion(
                self.api_url,
                self.headers(),
                payload,
                self.on_stream,
                timeout=timeout_seconds,
            )
        else:
            result = await post_json(
                self.api_url,
                self.headers(),
                payload,
                timeout=timeout_seconds,
            )
        choices = result.get("choices", [])
        if not choices or not isinstance(choices[0], dict):
            raise RuntimeError(f"{self.label} returned no completion choices")
        message = choices[0].get("message", {})
        calls = read_tool_calls(message)
        content = message.get("content") or ""
        if not isinstance(content, str) or not (content or calls):
            raise RuntimeError(f"{self.label} returned no text content")
        usage = result.get("usage", {})
        input_tokens = int(usage.get("prompt_tokens", 0))
        output_tokens = int(usage.get("completion_tokens", 0))
        return ModelResponse(
            content=content,
            tokens_input=input_tokens,
            tokens_output=output_tokens,
            cost_usd=self.calculate_cost(input_tokens, output_tokens),
            model_name=self.model_name,
            tool_calls=calls,
            finish_reason=str(choices[0].get("finish_reason") or "stop"),
            raw_response=result,
        )
