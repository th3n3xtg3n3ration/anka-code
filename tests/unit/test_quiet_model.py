# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A model that goes quiet is said so after a minute, and a request sent again is said so too."""

import asyncio

import pytest

from anka.cli.credentials import Credentials
from anka.gateway import AIGateway, GatewayRequest, router
from anka.gateway.base import GatewayResponse
from anka.gateway.router import NoOutputError

MODEL = "claude-sonnet-5-6"


class Keys:
    """Credentials with one fake key: no real provider is ever reached."""

    def load_credentials(self):
        return Credentials(anthropic_api_key="test-key")


def events_of(sink):
    return lambda kind, fragment: sink.append((kind, fragment))


class SilentAdapter:
    """Never answers: the reply waits until it is cancelled."""

    def __init__(self):
        self.on_stream = None

    async def complete(self, *_args, **_kwargs):
        await asyncio.Event().wait()


@pytest.fixture
def short_waits(monkeypatch):
    monkeypatch.setattr(router, "DEFAULT_FIRST_OUTPUT_SECONDS", 0.6)
    monkeypatch.setattr(router, "QUIET_NOTICE_SECONDS", 0.2)


async def test_a_silent_model_is_said_quiet_once_before_it_is_given_up(short_waits):
    gateway = AIGateway(credential_manager=Keys())
    sink = []
    adapter = SilentAdapter()
    reply = adapter.complete()
    request = GatewayRequest(prompt="p", model_name=MODEL, on_stream=events_of(sink))
    with pytest.raises(NoOutputError):
        await gateway._watch(adapter, reply, request)
    assert sink == [("start", MODEL), ("quiet", MODEL)]


async def test_a_fast_answer_is_not_called_quiet(short_waits):
    gateway = AIGateway(credential_manager=Keys())
    sink = []
    adapter = SilentAdapter()

    class Reply:
        content, tokens_input, tokens_output = "done", 1, 1
        cost_usd, cost_known, model_name, finish_reason = 0.0, True, MODEL, "stop"
        tool_calls, native, thinking_tokens = [], {}, 0

    async def quick():
        return Reply()

    request = GatewayRequest(prompt="p", model_name=MODEL, on_stream=events_of(sink))
    result = await gateway._watch(adapter, quick(), request)
    assert result.content == "done"
    assert ("quiet", MODEL) not in sink


async def test_a_silent_request_sent_again_is_said_so(monkeypatch, short_waits):
    gateway = AIGateway(credential_manager=Keys())
    calls = []

    async def invoke(request, creds):
        calls.append(request.model_name)
        if len(calls) == 1:
            raise NoOutputError("no output for 1s")
        return GatewayResponse(text="again", model_name=MODEL)

    monkeypatch.setattr(gateway, "_invoke_model_adapter", invoke)
    sink = []
    request = GatewayRequest(
        prompt="p", model_name=MODEL, max_attempts=2, on_stream=events_of(sink)
    )
    response = await gateway.execute_request(request, backoff_base_s=0.0)
    assert response.text == "again"
    assert calls == [MODEL, MODEL]
    assert ("resend", MODEL) in sink


async def test_a_silent_request_is_retried_without_a_listener(monkeypatch):
    gateway = AIGateway(credential_manager=Keys())
    calls = []

    async def invoke(request, creds):
        calls.append(request.model_name)
        raise NoOutputError("no output")

    monkeypatch.setattr(gateway, "_invoke_model_adapter", invoke)
    with pytest.raises(RuntimeError, match="no output"):
        await gateway.execute_request(
            GatewayRequest(prompt="p", model_name=MODEL, max_attempts=2), backoff_base_s=0.0
        )
    assert calls == [MODEL, MODEL]


async def test_the_free_router_says_when_it_sends_a_silent_request_again(monkeypatch, short_waits):
    class OpenRouterKey:
        def load_credentials(self):
            return Credentials(openrouter_api_key="test-key")

    gateway = AIGateway(credential_manager=OpenRouterKey())
    calls = []

    async def invoke(request, creds):
        calls.append(request.model_name)
        if len(calls) == 1:
            raise NoOutputError("no output for 1s")
        return GatewayResponse(text="again", model_name=router.FREE_MODEL)

    monkeypatch.setattr(gateway, "_invoke_model_adapter", invoke)
    sink = []
    request = GatewayRequest(
        prompt="p", model_name=router.FREE_MODEL, max_attempts=2, on_stream=events_of(sink)
    )
    response = await gateway.execute_request(request, backoff_base_s=0.0)
    assert response.text == "again"
    assert ("resend", router.FREE_MODEL) in sink
