# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Provider adapter contract tests."""

import pytest

from anka.models import (
    AnthropicAdapter,
    DeepSeekAdapter,
    GoogleAdapter,
    OpenAIAdapter,
    OpenRouterAdapter,
)
from anka.models.adapters import openrouter as openrouter_module
from anka.protocols import AnkaMessage, MessageRole


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("adapter_class", "model_name"),
    [
        (AnthropicAdapter, "claude-sonnet-5-6"),
        (OpenAIAdapter, "gpt-4o"),
        (GoogleAdapter, "gemini-2.5-flash"),
        (DeepSeekAdapter, "deepseek-v3"),
        (OpenRouterAdapter, "openrouter/free"),
    ],
)
async def test_remote_adapters_require_credentials(adapter_class, model_name):
    # Built inside the test: adapters read the environment when constructed.
    adapter = adapter_class(model_name=model_name)
    message = AnkaMessage(role=MessageRole.USER, content="Hello")

    with pytest.raises(RuntimeError, match="not configured"):
        await adapter.complete([message])


@pytest.mark.asyncio
async def test_openrouter_free_prefers_throughput_and_reports_resolved_model(monkeypatch):
    captured = {}

    async def fake_post_json(url, headers, payload, *, timeout):
        captured.update(url=url, headers=headers, payload=payload, timeout=timeout)
        return {
            "model": "meta-llama/llama-3.3-70b-instruct:free",
            "choices": [{"message": {"content": "Merhaba!"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2},
        }

    monkeypatch.setattr(openrouter_module, "post_json", fake_post_json)
    adapter = OpenRouterAdapter(model_name="openrouter/free", api_key="test-key")

    response = await adapter.complete(
        [AnkaMessage(role=MessageRole.USER, content="Selam")],
        timeout_seconds=7.5,
    )

    assert captured["payload"]["provider"] == {"sort": "throughput"}
    assert captured["timeout"] == 7.5
    assert response.model_name == "meta-llama/llama-3.3-70b-instruct:free"
    assert response.cost_usd == 0.0
