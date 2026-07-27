"""Provider adapter contract tests."""

import pytest

from anka.models import (
    AnthropicAdapter,
    DeepSeekAdapter,
    GoogleAdapter,
    OpenAIAdapter,
    OpenRouterAdapter,
)
from anka.protocols import AnkaMessage, MessageRole


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "adapter",
    [
        AnthropicAdapter(model_name="claude-3-5-sonnet"),
        OpenAIAdapter(model_name="gpt-4o"),
        GoogleAdapter(model_name="gemini-2.5-flash"),
        DeepSeekAdapter(model_name="deepseek-v3"),
        OpenRouterAdapter(model_name="openrouter/auto"),
    ],
)
async def test_remote_adapters_require_credentials(adapter):
    message = AnkaMessage(role=MessageRole.USER, content="Hello")

    with pytest.raises(RuntimeError, match="not configured"):
        await adapter.complete([message])
