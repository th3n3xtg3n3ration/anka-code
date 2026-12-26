# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Models behind any server that speaks the OpenAI chat protocol."""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from anka.cli.config.manager import EndpointConfig
from anka.models.adapters.http import ProviderError, get_json
from anka.models.adapters.openai import OpenAIAdapter
from anka.models.base import ModelCapabilities

LOCAL_HOST = re.compile(r"^https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::|/|$)")
VARIABLE = re.compile(r"\$\{(\w+)\}")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def expanded(value: str) -> str:
    """Fill in ${NAME} from the environment; errors name the variable, never its value."""
    missing = sorted({word for word in VARIABLE.findall(value) if word not in os.environ})
    if missing:
        raise RuntimeError(f"the environment variable {', '.join(missing)} is not set")
    return VARIABLE.sub(lambda match: os.environ[match.group(1)], value)


def endpoint_headers(endpoint: EndpointConfig) -> Dict[str, str]:
    key = os.environ.get(endpoint.api_key_env, "").strip() if endpoint.api_key_env else ""
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    for name, value in endpoint.headers.items():
        filled = expanded(value)
        if CONTROL.search(name) or CONTROL.search(filled):
            # Said without the value: it may be a key.
            raise RuntimeError(f"the header {name} of the endpoint has a control character")
        headers[name] = filled  # The user's own header wins over the key.
    return headers


def endpoint_url(endpoint: EndpointConfig, path: str) -> str:
    """The address of one of the server's paths, with the configured query added."""
    parts = urlsplit(f"{endpoint.url.rstrip('/')}/{path}")
    extra = [(name, expanded(value)) for name, value in endpoint.query.items()]
    return urlunsplit(parts._replace(query=urlencode([*parse_qsl(parts.query), *extra])))


def is_local(endpoint: EndpointConfig) -> bool:
    return LOCAL_HOST.match(endpoint.url) is not None


def scrubbed(message: str, endpoint: EndpointConfig) -> str:
    """Hide the query and the keys of an endpoint in a message, since they may be secrets."""
    secrets: List[str] = [os.environ.get(endpoint.api_key_env, "")] if endpoint.api_key_env else []
    try:
        secrets += [
            expanded(value) for value in [*endpoint.query.values(), *endpoint.headers.values()]
        ]
        full = endpoint_url(endpoint, "chat/completions")
    except RuntimeError:
        full = ""  # The variable is missing; there is no address to show, nor values to hide.
    text = message
    if full and "?" in full:
        text = text.replace(full, full.split("?", 1)[0])
    for secret in sorted({item for item in secrets if len(item) >= 3}, key=len, reverse=True):
        text = text.replace(secret, "***")
    return text


def list_endpoint_models(endpoint: EndpointConfig, timeout: float = 5.0) -> List[str]:
    """Return the configured models, or else those the server names."""
    if endpoint.models:
        return list(endpoint.models)
    try:
        url = endpoint_url(endpoint, "models")
        found = get_json(url, endpoint_headers(endpoint), timeout=timeout).get("data", [])
        return [str(model["id"]) for model in found]
    except (ProviderError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        # One server with a missing variable must not hide the others; a request names it.
        return []


class CompatibleAdapter(OpenAIAdapter):
    """Adapter for LM Studio, vLLM, llama.cpp, Groq, and similar servers."""

    needs_key = False

    def __init__(self, model_name: str, name: str, endpoint: EndpointConfig) -> None:
        super().__init__(model_name)
        self.label = name
        self.endpoint = endpoint

    @property
    def api_url(self) -> str:  # Computed when used: a missing variable is an error of the request.
        return endpoint_url(self.endpoint, "chat/completions")

    def headers(self) -> Dict[str, str]:
        return endpoint_headers(self.endpoint)

    async def complete(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return await super().complete(*args, **kwargs)
        except Exception as exc:
            # Errors go to the user and to logs; neither may show the query or the keys.
            error: Any = exc
            seen: set = set()
            while error is not None and id(error) not in seen:
                seen.add(id(error))
                if error.args:
                    error.args = tuple(scrubbed(str(item), self.endpoint) for item in error.args)
                error = error.__cause__ or error.__context__
            raise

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
