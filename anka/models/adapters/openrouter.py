# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Anka model adapter for the OpenRouter unified API."""

import logging
import os
from typing import Any, Dict, List, Optional

from anka.models.adapters.chat_format import (
    chat_messages,
    chat_tools,
    read_tool_calls,
    reasoning_tokens,
)
from anka.models.adapters.http import (
    EmptyReplyError,
    post_json,
    stream_chat_completion,
)
from anka.models.base import ModelAdapter, ModelCapabilities, ModelResponse
from anka.protocols.messages import AnkaMessage

logger = logging.getLogger("anka.models.adapters.openrouter")


class OpenRouterAdapter(ModelAdapter):
    """Adapter for OpenRouter Unified API (https://openrouter.ai/api/v1)."""

    def __init__(
        self,
        model_name: str = "openrouter/free",
        api_key: Optional[str] = None,
    ) -> None:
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
        timeout_seconds: float = 60.0,
    ) -> ModelResponse:
        """Execute OpenRouter API request."""
        if not self.api_key:
            raise RuntimeError("OpenRouter API key is not configured")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-Title": "Anka Code",
            "Content-Type": "application/json",
            "User-Agent": "Anka",
        }

        payload_messages = chat_messages(messages, system_prompt)

        model_id = self.model_name
        if model_id == "claude-3-5-sonnet":
            model_id = "anthropic/claude-3.5-sonnet:beta"

        payload: Dict[str, Any] = {
            "model": model_id,
            "messages": payload_messages,
            "temperature": temperature,
            "max_tokens": max_tokens or 2048,
        }
        if model_id == "openrouter/free":
            payload["provider"] = {"sort": "throughput"}
            # Free models otherwise reason for up to a minute about trivial requests.
            payload["reasoning"] = {"enabled": False}
        self.sent_effort = bool(self.effort)
        if self.sent_effort:
            # What the user asked for also beats the switch-off above.
            payload["reasoning"] = {"effort": self.effort}

        if tools:
            payload["tools"] = chat_tools(tools)
            if model_id.lstrip("~").startswith("anthropic/"):
                # An agent resends a growing conversation. Others cache it by themselves;
                # Claude has to be asked, or every step costs the full price again.
                payload["cache_control"] = {"type": "ephemeral"}

        if self.on_stream is not None:
            result = await stream_chat_completion(
                self.api_url,
                headers,
                payload,
                self.on_stream,
                timeout=timeout_seconds,
            )
        else:
            result = await post_json(
                self.api_url,
                headers,
                payload,
                timeout=timeout_seconds,
            )
        choices = result.get("choices", [])
        if not choices or not isinstance(choices[0], dict):
            raise RuntimeError("OpenRouter returned no completion choices")
        message = choices[0].get("message", {})
        calls = read_tool_calls(message)
        choice = message.get("content") or ""
        if not isinstance(choice, str) or not (choice or calls):
            raise EmptyReplyError(
                "OpenRouter returned no text content", choices[0].get("finish_reason")
            )
        usage = result.get("usage", {})
        input_tokens = int(usage.get("prompt_tokens", 0))
        output_tokens = int(usage.get("completion_tokens", 0))
        reported_cost = usage.get("cost")
        cost_known = True
        if isinstance(reported_cost, (int, float)):
            cost_usd = float(reported_cost)
        elif self.model_name == "openrouter/free":
            cost_usd = 0.0
        else:
            # A guess, so that the budget still counts; the price depends on the model.
            cost_usd = self.calculate_cost(input_tokens, output_tokens)
            cost_known = False
        resolved_model = result.get("model")
        return ModelResponse(
            content=choice,
            tokens_input=input_tokens,
            tokens_output=output_tokens,
            cost_usd=cost_usd,
            cost_known=cost_known,
            model_name=resolved_model if isinstance(resolved_model, str) else self.model_name,
            tool_calls=calls,
            finish_reason=str(choices[0].get("finish_reason") or "stop"),
            raw_response=result,
            thinking_tokens=reasoning_tokens(usage),
        )
