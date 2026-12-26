# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A model that says nothing, or a provider that is away for a minute, must not end the work."""

import pytest

from anka.agent import Agent, AgentEvents, engine
from anka.cli.credentials import Credentials
from anka.gateway import AIGateway, GatewayRequest, UnreachableError
from anka.gateway.router import NoOutputError
from anka.models.adapters.http import EmptyReplyError, ProviderError
from tests.scripted import MODEL, ScriptedGateway, call

READ = call("read_file", path="a.py")


@pytest.fixture
def waits(monkeypatch):
    waited = []

    async def sleep(seconds):
        waited.append(seconds)

    monkeypatch.setattr(engine.asyncio, "sleep", sleep)
    return waited


def project(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


async def test_an_empty_reply_is_answered_with_other_words(tmp_path):
    gateway = ScriptedGateway(
        READ, EmptyReplyError("silent"), EmptyReplyError("silent"), "It is 1."
    )
    report = await Agent(gateway, project(tmp_path), AgentEvents()).run("What is x?", model=MODEL)
    assert report.text == "It is 1."
    first, again = gateway.requests[1], gateway.requests[2]
    assert not first.retry_empty
    assert again.messages[-1].content == engine.EMPTY_NOTE
    # The note goes out once, also after the second silence, and is not kept.
    assert [m.content for m in gateway.requests[3].messages].count(engine.EMPTY_NOTE) == 1


async def test_a_model_that_thought_too_long_is_asked_to_think_less(tmp_path):
    gateway = ScriptedGateway(EmptyReplyError("silent", "length"), "Done.")
    await Agent(gateway, project(tmp_path), AgentEvents()).run("What is x?", model=MODEL)
    assert [request.effort for request in gateway.requests] == ["", "low"]


async def test_silence_without_end_is_an_error(tmp_path):
    gateway = ScriptedGateway(*[EmptyReplyError("silent")] * 9)
    with pytest.raises(RuntimeError, match="no answer 4 times"):
        await Agent(gateway, project(tmp_path), AgentEvents()).run("What is x?", model=MODEL)
    assert len(gateway.requests) == 4


async def test_an_outage_in_the_middle_is_waited_out(tmp_path, waits):
    gateway = ScriptedGateway(READ, UnreachableError("busy"), UnreachableError("busy"), "It is 1.")
    report = await Agent(gateway, project(tmp_path), AgentEvents()).run("What is x?", model=MODEL)
    assert report.text == "It is 1."
    assert waits == list(engine.OUTAGE_WAITS[:2])


async def test_an_outage_at_the_start_is_told_at_once(tmp_path, waits):
    gateway = ScriptedGateway(UnreachableError("busy"))
    with pytest.raises(UnreachableError):
        await Agent(gateway, project(tmp_path), AgentEvents()).run("What is x?", model=MODEL)
    assert waits == []


@pytest.mark.parametrize(
    "failure, expected, asked",
    [
        (EmptyReplyError("silent"), EmptyReplyError, 1),
        (ProviderError("busy", status=503), UnreachableError, 2),
        (NoOutputError("silent"), UnreachableError, 2),
        (ProviderError("no", status=401, retryable=False), RuntimeError, 1),
    ],
)
async def test_the_gateway_says_which_kind_of_failure_it_was(monkeypatch, failure, expected, asked):
    class Known:
        def load_credentials(self):
            return Credentials(openrouter_api_key="test-key")

    gateway = AIGateway(credential_manager=Known())
    tries = []

    async def fail(_request, _creds):
        tries.append(1)
        raise failure

    monkeypatch.setattr(gateway, "_invoke_model_adapter", fail)
    request = GatewayRequest(
        prompt="hi", model_name="a/b", max_attempts=2, allow_fallbacks=False, retry_empty=False
    )
    with pytest.raises(RuntimeError) as caught:
        await gateway.execute_request(request, backoff_base_s=0)
    assert type(caught.value) is expected
    assert len(tries) == asked
