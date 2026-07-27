"""
Anka Model Adapter - Google Gemini
"""

import logging
import os
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from anka.models.adapters.http import post_json
from anka.models.base import ModelAdapter, ModelCapabilities, ModelResponse
from anka.protocols.messages import AnkaMessage

logger = logging.getLogger("anka.models.adapters.google")


class GoogleAdapter(ModelAdapter):
    """Adapter for Google Gemini API (Gemini 2.5 Pro, Gemini 2.5 Flash)."""

    def __init__(self, model_name: str = "gemini-2.5-flash", api_key: Optional[str] = None) -> None:
        super().__init__(model_name, api_key or os.environ.get("GEMINI_API_KEY"))

    def capabilities(self) -> ModelCapabilities:
        if "pro" in self.model_name:
            return ModelCapabilities(
                max_context_window=2_000_000,
                max_output_tokens=8192,
                input_cost_per_1m=1.25,
                output_cost_per_1m=10.0,
                speed_tier="medium",
                reasoning_score=0.94,
            )
        # Default: Gemini 2.5 Flash
        return ModelCapabilities(
            max_context_window=1_000_000,
            max_output_tokens=8192,
            input_cost_per_1m=0.15,
            output_cost_per_1m=0.60,
            speed_tier="fast",
            reasoning_score=0.88,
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
            raise RuntimeError("Gemini API key is not configured")

        contents = []
        for message in messages:
            role = "model" if message.role.value in {"agent", "assistant"} else "user"
            contents.append({"role": role, "parts": [{"text": message.content}]})
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens or 2048,
            },
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        result = await post_json(
            (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{quote(self.model_name, safe='')}:generateContent?key={quote(self.api_key, safe='')}"
            ),
            {},
            payload,
            timeout=timeout_seconds,
        )
        candidates = result.get("candidates", [])
        if not candidates or not isinstance(candidates[0], dict):
            raise RuntimeError("Gemini returned no candidates")
        parts = candidates[0].get("content", {}).get("parts", [])
        content = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        if not content:
            raise RuntimeError("Gemini returned no text content")
        usage = result.get("usageMetadata", {})
        input_tokens = int(usage.get("promptTokenCount", 0))
        output_tokens = int(usage.get("candidatesTokenCount", 0))
        return ModelResponse(
            content=content,
            tokens_input=input_tokens,
            tokens_output=output_tokens,
            cost_usd=self.calculate_cost(input_tokens, output_tokens),
            model_name=self.model_name,
            finish_reason=str(candidates[0].get("finishReason") or "stop").lower(),
            raw_response=result,
        )
