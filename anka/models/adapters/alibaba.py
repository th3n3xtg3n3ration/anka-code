"""
Anka Model Adapter - Alibaba Qwen
"""

import os
import logging
from typing import Any, Dict, List, Optional
from anka.models.base import ModelAdapter, ModelCapabilities, ModelResponse
from anka.protocols.messages import AnkaMessage
from anka.models.adapters.http import post_json

logger = logging.getLogger("anka.models.adapters.alibaba")


class AlibabaAdapter(ModelAdapter):
    """Adapter for Alibaba Qwen API (Qwen 2.5 Coder)."""

    def __init__(self, model_name: str = "qwen-2.5-coder", api_key: Optional[str] = None) -> None:
        super().__init__(model_name, api_key or os.environ.get("DASHSCOPE_API_KEY"))

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            max_context_window=128_000,
            max_output_tokens=8192,
            input_cost_per_1m=0.16,
            output_cost_per_1m=0.64,
            speed_tier="fast",
            reasoning_score=0.89,
        )

    async def complete(
        self,
        messages: List[AnkaMessage],
        system_prompt: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> ModelResponse:
        if not self.api_key:
            raise RuntimeError("DashScope API key is not configured")
        payload_messages: List[Dict[str, str]] = []
        if system_prompt:
            payload_messages.append({"role": "system", "content": system_prompt})
        for message in messages:
            role = "assistant" if message.role.value in {"agent", "assistant"} else message.role.value
            payload_messages.append({"role": role, "content": message.content})
        model_aliases = {"qwen-2.5-coder": "qwen2.5-coder-32b-instruct"}
        payload: Dict[str, Any] = {
            "model": model_aliases.get(self.model_name, self.model_name),
            "messages": payload_messages,
            "temperature": temperature,
            "max_tokens": max_tokens or 2048,
        }
        if tools:
            payload["tools"] = tools
        result = await post_json(
            "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions",
            {"Authorization": f"Bearer {self.api_key}"},
            payload,
        )
        choices = result.get("choices", [])
        if not choices or not isinstance(choices[0], dict):
            raise RuntimeError("DashScope returned no completion choices")
        content = choices[0].get("message", {}).get("content", "")
        if not isinstance(content, str) or not content:
            raise RuntimeError("DashScope returned no text content")
        usage = result.get("usage", {})
        input_tokens = int(usage.get("prompt_tokens", 0))
        output_tokens = int(usage.get("completion_tokens", 0))
        return ModelResponse(
            content=content,
            tokens_input=input_tokens,
            tokens_output=output_tokens,
            cost_usd=self.calculate_cost(input_tokens, output_tokens),
            model_name=self.model_name,
            finish_reason=str(choices[0].get("finish_reason") or "stop"),
            raw_response=result,
        )
