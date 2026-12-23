"""
Anka Model Adapter - Local Ollama Models
"""

import logging
from typing import Any, Dict, List, Optional

from anka.models.adapters.http import ProviderError, get_json, post_json
from anka.models.base import ModelAdapter, ModelCapabilities, ModelResponse
from anka.protocols.messages import AnkaMessage

logger = logging.getLogger("anka.models.adapters.local_ollama")


def list_local_models(host: str = "http://localhost:11434", timeout: float = 5.0) -> List[str]:
    """Return installed models, most recently modified first, or an empty list.

    A stopped server refuses at once; only one that is busy generating is slow.
    """
    try:
        models = get_json(f"{host.rstrip('/')}/api/tags", timeout=timeout).get("models", [])
        return [str(model["name"]) for model in models]
    except (ProviderError, ValueError, KeyError, TypeError):
        return []


class OllamaAdapter(ModelAdapter):
    """Adapter for local models via Ollama (zero API monetary cost)."""

    def __init__(
        self, model_name: str = "llama3.3:70b", host: str = "http://localhost:11434"
    ) -> None:
        super().__init__(model_name, api_key=None)
        self.host = host

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            max_context_window=32_000,
            max_output_tokens=4096,
            input_cost_per_1m=0.0,
            output_cost_per_1m=0.0,
            speed_tier="medium",
            reasoning_score=0.82,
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
        payload_messages: List[Dict[str, str]] = []
        if system_prompt:
            payload_messages.append({"role": "system", "content": system_prompt})
        for message in messages:
            role = (
                "assistant" if message.role.value in {"agent", "assistant"} else message.role.value
            )
            payload_messages.append({"role": role, "content": message.content})
        payload: Dict[str, Any] = {
            "model": self.model_name,
            "messages": payload_messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens or 2048,
                # Ollama's small default silently drops the start of long prompts.
                "num_ctx": 16_384,
            },
        }
        if tools:
            payload["tools"] = tools

        result = await post_json(
            f"{self.host.rstrip('/')}/api/chat",
            {},
            payload,
            timeout=timeout_seconds,
        )
        content = result.get("message", {}).get("content", "")
        if not isinstance(content, str) or not content:
            raise RuntimeError("Ollama returned no text content")
        input_tokens = int(result.get("prompt_eval_count", 0))
        output_tokens = int(result.get("eval_count", 0))
        return ModelResponse(
            content=content,
            tokens_input=input_tokens,
            tokens_output=output_tokens,
            cost_usd=0.0,
            model_name=self.model_name,
            finish_reason=str(result.get("done_reason") or "stop"),
            raw_response=result,
        )
