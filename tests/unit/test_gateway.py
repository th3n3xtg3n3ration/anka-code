"""Provider gateway routing and fallback tests."""

import pytest

from anka.cli.credentials import Credentials
from anka.gateway import AIGateway, GatewayRequest, GatewayResponse, NoProviderError, router
from anka.models.adapters.http import ProviderError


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
    assert "claude-sonnet-5-6" in models


@pytest.mark.asyncio
async def test_ai_gateway_provider_resolution():
    gateway = AIGateway()
    assert gateway.resolve_provider_for_model("claude-sonnet-5-6") == "anthropic"
    assert gateway.resolve_provider_for_model("gpt-4o") == "openai"
    assert gateway.resolve_provider_for_model("llama3.3:70b") == "ollama"
    assert gateway.resolve_provider_for_model("deepseek-v3") == "deepseek"


@pytest.mark.asyncio
async def test_ai_gateway_execution_flow():
    gateway = AIGateway(
        credential_manager=StaticCredentialManager(Credentials(anthropic_api_key="test-key"))
    )
    seen_models = []

    async def fake_invoke(request, _credentials):
        seen_models.append(request.model_name)
        return GatewayResponse(text="working response", model_name=request.model_name)

    gateway._invoke_model_adapter = fake_invoke
    req = GatewayRequest(
        prompt="Write a Python hello world function.",
        model_name="claude-sonnet-5-6",
        max_tokens=100,
    )
    resp = await gateway.execute_request(req, max_retries=1)
    assert isinstance(resp, GatewayResponse)
    assert resp.model_name == "claude-sonnet-5-6"
    assert len(resp.text) > 0
    assert req.model_name == "claude-sonnet-5-6"
    assert seen_models == ["claude-sonnet-5-6"]


@pytest.mark.asyncio
async def test_ai_gateway_skips_unconfigured_provider_and_falls_back():
    gateway = AIGateway(
        credential_manager=StaticCredentialManager(Credentials(openrouter_api_key="test-key"))
    )
    seen_models = []

    async def fake_invoke(request, _credentials):
        seen_models.append(request.model_name)
        return GatewayResponse(text="fallback response", model_name=request.model_name)

    gateway._invoke_model_adapter = fake_invoke
    response = await gateway.execute_request(
        GatewayRequest(prompt="hello", model_name="claude-sonnet-5-6"),
        max_retries=1,
    )

    assert response.model_name == "openrouter/free"
    assert seen_models == ["openrouter/free"]


@pytest.mark.asyncio
async def test_fast_request_does_not_retry_or_fallback():
    gateway = AIGateway(
        credential_manager=StaticCredentialManager(Credentials(openrouter_api_key="test-key"))
    )
    seen_models = []

    async def failing_invoke(request, _credentials):
        seen_models.append(request.model_name)
        raise RuntimeError("provider unavailable")

    gateway._invoke_model_adapter = failing_invoke

    with pytest.raises(RuntimeError, match="provider unavailable"):
        await gateway.execute_request(
            GatewayRequest(
                prompt="hello",
                model_name="openrouter/free",
                max_attempts=1,
                allow_fallbacks=False,
            )
        )

    assert seen_models == ["openrouter/free"]


@pytest.mark.asyncio
async def test_local_model_is_never_replaced_by_a_cloud_model():
    gateway = AIGateway(
        credential_manager=StaticCredentialManager(Credentials(anthropic_api_key="test-key"))
    )

    async def forbidden(_request, _credentials):
        raise AssertionError("code chosen to stay on this machine was sent out")

    gateway._invoke_model_adapter = forbidden
    with pytest.raises(NoProviderError, match="local model llama3.3:70b is not available"):
        await gateway.execute_request(GatewayRequest(prompt="hello", model_name="llama3.3:70b"))


@pytest.mark.asyncio
async def test_free_model_falls_back_only_to_a_local_one(monkeypatch):
    monkeypatch.setattr(router, "list_local_models", lambda _host: ["gemma3:4b"])
    gateway = AIGateway(
        credential_manager=StaticCredentialManager(
            Credentials(openrouter_api_key="test-key", anthropic_api_key="paid-key")
        )
    )
    seen = []

    async def quiet_cloud(request, _credentials):
        seen.append(request.model_name)
        if request.model_name == "openrouter/free":
            raise router.NoOutputError("no output for 20s")
        return GatewayResponse(text="ok", model_name=request.model_name)

    gateway._invoke_model_adapter = quiet_cloud
    for _ in range(2):
        request = GatewayRequest(prompt="hello", model_name="openrouter/free")
        assert (await gateway.execute_request(request)).model_name == "gemma3:4b"
    # The second request does not wait for the quiet model again.
    assert seen == ["openrouter/free", "gemma3:4b", "gemma3:4b"]


@pytest.mark.asyncio
async def test_busy_local_server_does_not_end_a_running_task(monkeypatch):
    answers = [["qwen3:4b"], []]
    monkeypatch.setattr(router, "list_local_models", lambda _host: answers.pop(0))
    gateway = AIGateway(credential_manager=StaticCredentialManager(Credentials()))

    async def fake_invoke(request, _credentials):
        return GatewayResponse(text="ok", model_name=request.model_name)

    gateway._invoke_model_adapter = fake_invoke
    for _ in range(3):
        request = GatewayRequest(prompt="hello", model_name="qwen3:4b")
        assert (await gateway.execute_request(request)).text == "ok"


@pytest.mark.asyncio
async def test_retry_policy_follows_the_provider(monkeypatch):
    delays = []

    async def record(delay):
        delays.append(delay)

    monkeypatch.setattr(router.asyncio, "sleep", record)
    gateway = AIGateway(
        credential_manager=StaticCredentialManager(Credentials(openai_api_key="test-key"))
    )
    errors = [
        ProviderError("slow down", status=429, retry_after=7.0),
        ProviderError("bad request", status=400, retryable=False),
    ]
    calls = []

    async def failing(_request, _credentials):
        calls.append(1)
        raise errors[len(calls) - 1]

    gateway._invoke_model_adapter = failing
    with pytest.raises(RuntimeError, match="bad request"):
        await gateway.execute_request(
            GatewayRequest(prompt="x", model_name="gpt-4o", allow_fallbacks=False)
        )
    assert len(calls) == 2
    assert delays == [7.0]


@pytest.mark.asyncio
async def test_missing_configuration_has_an_actionable_message():
    gateway = AIGateway(credential_manager=StaticCredentialManager(Credentials()))
    with pytest.raises(NoProviderError, match="anka login"):
        await gateway.execute_request(GatewayRequest(prompt="x"))


def test_local_models_that_cannot_chat_are_left_out(monkeypatch):
    from anka.models.adapters import local_ollama

    models = [
        {"name": "embed", "capabilities": ["embedding"]},
        {"name": "chat", "capabilities": ["completion", "tools"]},
        {"name": "older"},
    ]
    monkeypatch.setattr(local_ollama, "get_json", lambda _url, **_options: {"models": models})
    assert local_ollama.list_local_models() == ["chat", "older"]
