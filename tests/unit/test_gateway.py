# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Provider gateway routing and fallback tests."""

import pytest

from anka.cli.config.manager import ConfigManager
from anka.cli.credentials import Credentials
from anka.gateway import AIGateway, GatewayRequest, GatewayResponse, NoProviderError, router
from anka.models.adapters import google
from anka.models.adapters.http import ProviderError
from anka.models.adapters.local_ollama import OllamaAdapter
from anka.models.adapters.openai import OpenAIAdapter
from anka.models.base import ModelResponse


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
        GatewayRequest(prompt="hello", model_name="claude-sonnet-5-6", allow_fallbacks=True),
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
async def test_no_other_model_steps_in_unless_that_was_asked_for():
    keys = Credentials(openrouter_api_key="test-key", anthropic_api_key="paid-key")
    gateway = AIGateway(credential_manager=StaticCredentialManager(keys))
    seen = []

    async def used_up(request, _credentials):
        seen.append(request.model_name)
        raise RuntimeError("limit for today is used up")

    gateway._invoke_model_adapter = used_up
    with pytest.raises(RuntimeError):
        await gateway.execute_request(
            GatewayRequest(prompt="hello", model_name="some/model:free"), max_retries=1
        )
    assert set(seen) == {"some/model:free"}  # None that could cost money.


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
        request = GatewayRequest(prompt="hello", model_name="openrouter/free", allow_fallbacks=True)
        assert (await gateway.execute_request(request)).model_name == "gemma3:4b"
    # The free router picks another model each time, so it is asked twice; the second
    # request does not wait for it again.
    assert seen == ["openrouter/free", "openrouter/free", "gemma3:4b", "gemma3:4b"]


@pytest.mark.asyncio
async def test_one_silent_free_model_does_not_bring_in_a_local_one(monkeypatch):
    monkeypatch.setattr(router, "list_local_models", lambda _host: ["gemma3:4b"])
    keys = Credentials(openrouter_api_key="test-key")
    gateway = AIGateway(credential_manager=StaticCredentialManager(keys))
    seen = []

    async def once_quiet(request, _credentials):
        seen.append(request.model_name)
        if len(seen) == 1:
            raise router.NoOutputError("no output for 20s")
        return GatewayResponse(text="ok", model_name=request.model_name)

    gateway._invoke_model_adapter = once_quiet
    request = GatewayRequest(prompt="hello", model_name="openrouter/free")
    assert (await gateway.execute_request(request)).model_name == "openrouter/free"
    assert not gateway._slow_until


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
    # The first one stands in for a silent cloud model, so it has to be able to use tools.
    models.insert(0, {"name": "newest", "capabilities": ["completion", "vision"]})
    assert local_ollama.list_local_models() == ["chat", "older", "newest"]


DAILY = "Provider HTTP 429: Rate limit exceeded: free-models-per-day"


def limited(monkeypatch, fallbacks, failing, **keys):
    """A gateway whose failing models have used up their limit."""
    monkeypatch.setattr(router, "list_local_models", lambda _host: ["qwen3:4b"])
    gateway = AIGateway(credential_manager=StaticCredentialManager(Credentials(**keys)))
    gateway.fallback_models = fallbacks
    seen = []

    async def invoke(request, _credentials):
        seen.append(request.model_name)
        if request.model_name in failing:
            raise ProviderError(DAILY, status=429)
        return GatewayResponse(text="ok", model_name=request.model_name)

    gateway._invoke_model_adapter = invoke
    return gateway, seen


def chosen(model):
    return GatewayRequest(prompt="x", model_name=model, allow_fallbacks=False, max_attempts=3)


async def test_named_models_take_over_when_a_limit_is_used_up(monkeypatch):
    keys = {"openrouter_api_key": "k", "openai_api_key": "k"}
    gateway, seen = limited(monkeypatch, ["b/two:free", "gpt-4o"], ["a/one", "b/two:free"], **keys)
    assert (await gateway.execute_request(chosen("a/one"))).model_name == "gpt-4o"
    # Neither is asked again for every step, but the user's choice comes back later.
    await gateway.execute_request(chosen("a/one"))
    assert seen == ["a/one", "b/two:free", "gpt-4o", "gpt-4o"]
    gateway._slow_until.clear()
    await gateway.execute_request(chosen("a/one"))
    assert seen[4] == "a/one"


async def test_a_local_model_is_only_replaced_by_local_ones(monkeypatch):
    names = ["gpt-4o", "qwen3:4b"]
    gateway, seen = limited(monkeypatch, names, ["mine:1b"], openai_api_key="k")
    gateway._installed_models.add("mine:1b")
    assert (await gateway.execute_request(chosen("mine:1b"))).model_name == "qwen3:4b"
    assert seen == ["mine:1b", "qwen3:4b"]


async def test_without_substitutes_the_message_says_what_to_do(monkeypatch):
    gateway, seen = limited(monkeypatch, [], ["a/one"], openrouter_api_key="k", openai_api_key="k")
    for _ in range(2):
        with pytest.raises(RuntimeError, match="fallback_models"):
            await gateway.execute_request(chosen("a/one"))
    assert seen == ["a/one"] * 2


def test_projects_cannot_choose_substitutes(tmp_path):
    (tmp_path / ".anka.yaml").write_text("fallback_models: [gpt-4o]\n", encoding="utf-8")
    assert ConfigManager(workspace_path=tmp_path).load_config().fallback_models == []


@pytest.mark.parametrize(
    "error, used_up",
    [
        (ProviderError(DAILY, status=429), True),
        (ProviderError("You exceeded your current quota. Please retry in 1.2s", status=429), False),
        (ProviderError("Quota reached", status=429, retry_after=2.0), False),
        (ProviderError("You exceeded your current quota, check your billing", status=429), True),
        (ProviderError("Insufficient credits", status=402, retryable=False), True),
        (ProviderError("Your credit balance is too low", status=400, retryable=False), True),
        (ProviderError("daily is no valid field", status=400, retryable=False), False),
        (RuntimeError("daily"), False),
    ],
)
def test_only_limits_that_last_are_used_up(error, used_up):
    assert router.is_used_up(error) is used_up


async def test_a_resting_model_is_asked_when_no_substitute_can_be_used(monkeypatch):
    gateway, seen = limited(monkeypatch, ["gpt-4o"], ["a/one"], openrouter_api_key="k")
    for _ in range(2):
        with pytest.raises(RuntimeError, match="free-models-per-day|Model request failed"):
            await gateway.execute_request(chosen("a/one"))
    assert seen == ["a/one"] * 2


async def test_a_refused_request_is_no_reason_for_a_substitute(monkeypatch):
    gateway, seen = limited(monkeypatch, ["gpt-4o"], [], openrouter_api_key="k", openai_api_key="k")

    async def refuse(request, _credentials):
        seen.append(request.model_name)
        raise ProviderError("does not support tools", status=400, retryable=False)

    gateway._invoke_model_adapter = refuse
    with pytest.raises(RuntimeError, match="support tools"):
        await gateway.execute_request(chosen("a/one"))
    assert seen == ["a/one"]


def test_ollama_models_in_the_cloud_do_not_replace_local_ones(monkeypatch):
    gateway, _seen = limited(monkeypatch, ["gpt-oss:120b-cloud", "qwen3:4b"], [])
    assert gateway._chosen_fallbacks("mine:1b") == ["qwen3:4b"]


@pytest.mark.asyncio
async def test_a_local_model_can_be_named_the_way_other_tools_do(monkeypatch):
    monkeypatch.setattr(router, "list_local_models", lambda _host: ["qwen3:4b"])
    gateway = AIGateway(credential_manager=StaticCredentialManager(Credentials()))
    sent = []

    async def complete(self, *_args, **_options):
        sent.append(self.model_name)
        return ModelResponse("Hi", 1, 1, 0.0, self.model_name)

    monkeypatch.setattr(OllamaAdapter, "complete", complete)
    request = GatewayRequest(prompt="hello", model_name="ollama/qwen3:4b")
    assert (await gateway.execute_request(request)).model_name == "qwen3:4b"
    assert sent == ["qwen3:4b"] and gateway.is_known_model("ollama/other:1b")


@pytest.mark.asyncio
@pytest.mark.parametrize("name, known", [("gpt-4o", True), ("gpt-5-nano", False)])
async def test_a_guessed_price_is_marked_as_unknown(monkeypatch, name, known):
    gateway = AIGateway(credential_manager=StaticCredentialManager(Credentials(openai_api_key="k")))

    async def complete(self, *_args, **_options):
        return ModelResponse("Hi", 10, 10, self.calculate_cost(10, 10), self.model_name)

    monkeypatch.setattr(OpenAIAdapter, "complete", complete)
    monkeypatch.setattr(gateway, "resolve_provider_for_model", lambda _name: "openai")
    answer = await gateway.execute_request(GatewayRequest(prompt="hello", model_name=name))
    assert answer.cost_known is known and answer.cost_usd > 0


def test_a_local_model_without_a_tag_is_the_latest(monkeypatch):
    monkeypatch.setattr(router, "list_local_models", lambda _host: ["llama3:latest"])
    gateway = AIGateway(credential_manager=StaticCredentialManager(Credentials()))
    assert gateway._is_installed("ollama/llama3", "") and not gateway._is_installed("ollama/x", "")


@pytest.mark.asyncio
async def test_what_gemini_thinks_is_counted(monkeypatch):
    async def answer(*_arguments, **_options):
        usage = {"promptTokenCount": 5, "candidatesTokenCount": 2, "thoughtsTokenCount": 7}
        parts = {"content": {"parts": [{"text": "Hi"}]}}
        return {"candidates": [parts], "usageMetadata": usage}

    monkeypatch.setattr(google, "post_json", answer)
    response = await google.GoogleAdapter("gemini-2.5-pro", api_key="k").complete([])
    assert response.tokens_output == 9
