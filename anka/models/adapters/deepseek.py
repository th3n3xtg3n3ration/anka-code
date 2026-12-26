# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka Model Adapter - DeepSeek (DeepSeek-V3, DeepSeek-R1)
"""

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

logger = logging.getLogger("anka.models.adapters.deepseek")


class DeepSeekAdapter(ModelAdapter):
    """Adapter for DeepSeek API (DeepSeek-V3, DeepSeek-R1)."""

    def __init__(self, model_name: str = "deepseek-v3", api_key: Optional[str] = None) -> None:
        super().__init__(model_name, api_key or os.environ.get("DEEPSEEK_API_KEY"))

    def capabilities(self) -> ModelCapabilities:
        if "r1" in self.model_name:
            return ModelCapabilities(
                max_context_window=64_000,
                max_output_tokens=8192,
                input_cost_per_1m=0.55,
                output_cost_per_1m=2.19,
                speed_tier="medium",
                reasoning_score=0.96,
            )
        # Default: DeepSeek-V3
        return ModelCapabilities(
            max_context_window=64_000,
            max_output_tokens=8192,
            input_cost_per_1m=0.27,
            output_cost_per_1m=1.10,
            speed_tier="fast",
            reasoning_score=0.90,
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
            raise RuntimeError("DeepSeek API key is not configured")

        payload_messages = chat_messages(messages, system_prompt)
        model_aliases = {
            "deepseek-v3": "deepseek-chat",
            "deepseek-r1": "deepseek-reasoner",
        }
        payload: Dict[str, Any] = {
            "model": model_aliases.get(self.model_name, self.model_name),
            "messages": payload_messages,
            "max_tokens": max_tokens or 2048,
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = chat_tools(tools)
        self.sent_effort = bool(self.effort)
        if self.sent_effort:
            # DeepSeek knows low, high and max, and reads medium as high.
            payload["reasoning_effort"] = self.effort

        if self.on_stream is not None:
            result = await stream_chat_completion(
                "https://api.deepseek.com/chat/completions",
                {"Authorization": f"Bearer {self.api_key}"},
                payload,
                self.on_stream,
                timeout=timeout_seconds,
            )
        else:
            result = await post_json(
                "https://api.deepseek.com/chat/completions",
                {"Authorization": f"Bearer {self.api_key}"},
                payload,
                timeout=timeout_seconds,
            )
        choices = result.get("choices", [])
        if not choices or not isinstance(choices[0], dict):
            raise RuntimeError("DeepSeek returned no completion choices")
        message = choices[0].get("message", {})
        calls = read_tool_calls(message)
        content = message.get("content") or ""
        if not isinstance(content, str) or not (content or calls):
            raise EmptyReplyError(
                "DeepSeek returned no text content", choices[0].get("finish_reason")
            )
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
            thinking_tokens=reasoning_tokens(usage),
        )
