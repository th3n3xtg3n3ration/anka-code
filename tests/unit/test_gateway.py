"""
Unit Tests for anka/gateway (Milestone 2)
"""

import pytest
from anka.gateway import AIGateway, GatewayRequest, GatewayResponse
from anka.cli.credentials import Credentials


class StaticCredentialManager:
    def __init__(self, credentials):
        self.credentials = credentials

    def load_credentials(self):
        return self.credentials


@pytest.mark.asyncio
async def test_ai_gateway_model_discovery():
    gateway = AIGateway()
    models = gateway.list_available_models()
    assert isinstance(models, list)
    assert len(models) > 0
    assert "claude-3-5-sonnet" in models


@pytest.mark.asyncio
async def test_ai_gateway_provider_resolution():
    gateway = AIGateway()
    assert gateway.resolve_provider_for_model("claude-3-5-sonnet") == "anthropic"
    assert gateway.resolve_provider_for_model("gpt-4o") == "openai"
    assert gateway.resolve_provider_for_model("llama3.3:70b") == "ollama"
    assert gateway.resolve_provider_for_model("deepseek-v3") == "deepseek"


@pytest.mark.asyncio
async def test_ai_gateway_execution_flow():
    gateway = AIGateway(
        credential_manager=StaticCredentialManager(
            Credentials(anthropic_api_key="test-key")
        )
    )
    seen_models = []

    async def fake_invoke(request, _credentials):
        seen_models.append(request.model_name)
        return GatewayResponse(text="working response", model_name=request.model_name)

    gateway._invoke_model_adapter = fake_invoke
    req = GatewayRequest(
        prompt="Write a Python hello world function.",
        model_name="claude-3-5-sonnet",
        max_tokens=100,
    )
    resp = await gateway.execute_request(req, max_retries=1)
    assert isinstance(resp, GatewayResponse)
    assert resp.model_name == "claude-3-5-sonnet"
    assert len(resp.text) > 0
    assert req.model_name == "claude-3-5-sonnet"
    assert seen_models == ["claude-3-5-sonnet"]


@pytest.mark.asyncio
async def test_ai_gateway_streaming():
    gateway = AIGateway(
        credential_manager=StaticCredentialManager(
            Credentials(openai_api_key="test-key")
        )
    )

    async def fake_invoke(request, _credentials):
        return GatewayResponse(text="hi", model_name=request.model_name)

    gateway._invoke_model_adapter = fake_invoke
    req = GatewayRequest(prompt="Say hi", model_name="gpt-4o", max_tokens=20)
    chunks = []
    async for chunk in gateway.stream_request(req):
        chunks.append(chunk)

    assert len(chunks) > 0
    assert "".join(chunks) == "hi"


@pytest.mark.asyncio
async def test_ai_gateway_skips_unconfigured_provider_and_falls_back():
    gateway = AIGateway(
        credential_manager=StaticCredentialManager(
            Credentials(openrouter_api_key="test-key")
        )
    )
    seen_models = []

    async def fake_invoke(request, _credentials):
        seen_models.append(request.model_name)
        return GatewayResponse(text="fallback response", model_name=request.model_name)

    gateway._invoke_model_adapter = fake_invoke
    response = await gateway.execute_request(
        GatewayRequest(prompt="hello", model_name="claude-3-5-sonnet"),
        max_retries=1,
    )

    assert response.model_name == "openrouter/auto"
    assert seen_models == ["openrouter/auto"]
