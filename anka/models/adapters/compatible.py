"""Models behind any server that speaks the OpenAI chat protocol."""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List

from anka.cli.config.manager import EndpointConfig
from anka.models.adapters.http import ProviderError, get_json
from anka.models.adapters.openai import OpenAIAdapter
from anka.models.base import ModelCapabilities

LOCAL_HOST = re.compile(r"^https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::|/|$)")


def endpoint_headers(endpoint: EndpointConfig) -> Dict[str, str]:
    key = os.environ.get(endpoint.api_key_env, "").strip() if endpoint.api_key_env else ""
    return {"Authorization": f"Bearer {key}"} if key else {}


def is_local(endpoint: EndpointConfig) -> bool:
    return LOCAL_HOST.match(endpoint.url) is not None


def list_endpoint_models(endpoint: EndpointConfig, timeout: float = 5.0) -> List[str]:
    """Return the configured models, or else those the server names."""
    if endpoint.models:
        return list(endpoint.models)
    try:
        url = f"{endpoint.url.rstrip('/')}/models"
        found = get_json(url, endpoint_headers(endpoint), timeout=timeout).get("data", [])
        return [str(model["id"]) for model in found]
    except (ProviderError, ValueError, KeyError, TypeError, AttributeError):
        return []


class CompatibleAdapter(OpenAIAdapter):
    """Adapter for LM Studio, vLLM, llama.cpp, Groq, and similar servers."""

    needs_key = False

    def __init__(self, model_name: str, name: str, endpoint: EndpointConfig) -> None:
        super().__init__(model_name)
        self.label = name
        self.endpoint = endpoint
        self.api_url = f"{endpoint.url.rstrip('/')}/chat/completions"

    def headers(self) -> Dict[str, str]:
        return endpoint_headers(self.endpoint)

    def takes_effort(self) -> bool:
        return True  # The name says nothing here; a server that refuses is asked again.

    def add_effort(self, payload: Dict[str, Any]) -> None:
        payload["reasoning_effort"] = self.effort

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            max_context_window=self.endpoint.context_window,
            input_cost_per_1m=self.endpoint.input_usd_per_million,
            output_cost_per_1m=self.endpoint.output_usd_per_million,
        )
