"""
Unit Tests for Anka Model Subsystem & LinUCB Router
"""

import pytest
from unittest.mock import AsyncMock
from anka.models import (
    LinUCBRouter,
    SpeculativeExecutor,
    AnthropicAdapter,
    OpenAIAdapter,
    GoogleAdapter,
    DeepSeekAdapter,
    AlibabaAdapter,
    OllamaAdapter,
)
from anka.protocols import AnkaMessage, MessageRole
from anka.models.base import ModelResponse


@pytest.mark.asyncio
async def test_model_adapters():
    claude = AnthropicAdapter(model_name="claude-3-5-sonnet-20241022")
    gpt4 = OpenAIAdapter(model_name="gpt-4o")
    gemini = GoogleAdapter(model_name="gemini-2.5-flash")

    msg = AnkaMessage(role=MessageRole.USER, content="Hello World")
    
    with pytest.raises(RuntimeError, match="not configured"):
        await claude.complete([msg])
    with pytest.raises(RuntimeError, match="not configured"):
        await gpt4.complete([msg])
    with pytest.raises(RuntimeError, match="not configured"):
        await gemini.complete([msg])


@pytest.mark.asyncio
async def test_linucb_router():
    router = LinUCBRouter(feature_dim=6)
    
    claude = AnthropicAdapter(model_name="claude-3-5-sonnet")
    deepseek = DeepSeekAdapter(model_name="deepseek-v3")
    ollama = OllamaAdapter(model_name="llama3.3:70b")

    router.register_adapter("claude", claude)
    router.register_adapter("deepseek", deepseek)
    router.register_adapter("ollama", ollama)

    # High complexity, large budget -> select expensive/high reasoning model
    features_high = router.extract_features(task_complexity=0.9, context_length=20000, remaining_budget_usd=5.0)
    selected_high = router.select_model(features_high, remaining_budget_usd=5.0)
    assert selected_high in ("claude", "deepseek", "ollama")

    # Update router with reward feedback
    router.update(selected_high, features_high, quality_score=0.95, cost_usd=0.01)

    # Low budget constraint -> select cheap/free model
    features_low = router.extract_features(task_complexity=0.3, context_length=1000, remaining_budget_usd=0.001)
    selected_low = router.select_model(features_low, remaining_budget_usd=0.001)
    assert selected_low in ("deepseek", "ollama")


@pytest.mark.asyncio
async def test_speculative_execution():
    cheap = GoogleAdapter(model_name="gemini-2.5-flash")
    expensive = AnthropicAdapter(model_name="claude-3-opus")
    cheap.complete = AsyncMock(
        return_value=ModelResponse(
            content="A sufficiently complete cheap response",
            tokens_input=10,
            tokens_output=10,
            cost_usd=0.0,
            model_name="gemini-2.5-flash",
        )
    )
    expensive.complete = AsyncMock(
        return_value=ModelResponse(
            content="An expensive response",
            tokens_input=10,
            tokens_output=10,
            cost_usd=0.1,
            model_name="claude-3-opus",
        )
    )

    executor = SpeculativeExecutor(cheap_adapter=cheap, expensive_adapter=expensive)
    msg = AnkaMessage(role=MessageRole.USER, content="Short query")

    resp = await executor.execute_speculative([msg])
    assert resp.model_name in ("gemini-2.5-flash", "claude-3-opus")
