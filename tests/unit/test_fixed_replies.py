# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""fixed:FILE answers from a JSON file in order: no network, no money, no other model after it."""

import asyncio
import json
import socket

import pytest

from anka.gateway.base import GatewayRequest
from anka.gateway.router import AIGateway
from anka.models.adapters import fixed
from anka.models.adapters.fixed import FixedAdapter, FixedRepliesError, load
from anka.models.adapters.http import ProviderError
from anka.protocols.messages import AnkaMessage, MessageRole


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("a fixed model must not open a connection")

    monkeypatch.setattr(socket, "create_connection", refuse)


def write(tmp_path, data, name="replies.json"):
    path = tmp_path / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def ask(adapter):
    messages = [AnkaMessage(role=MessageRole.USER, content="hi")]
    return asyncio.run(adapter.complete(messages))


def test_replies_come_back_in_order_as_text_and_as_calls(tmp_path):
    path = write(
        tmp_path,
        [
            "first",
            {"text": "", "calls": [{"name": "read_file", "arguments": {"path": "a.py"}}]},
            {"text": "done"},
        ],
    )
    adapter = FixedAdapter(path)
    first = ask(adapter)
    assert (first.content, first.tool_calls, first.finish_reason) == ("first", [], "stop")
    second = ask(adapter)
    assert second.finish_reason == "tool_calls"
    assert second.tool_calls[0]["name"] == "read_file"
    assert second.tool_calls[0]["arguments"] == {"path": "a.py"}
    assert ask(adapter).content == "done"


def test_when_the_replies_are_used_up_the_request_fails_and_is_not_retried(tmp_path):
    adapter = FixedAdapter(write(tmp_path, ["only"]))
    ask(adapter)
    with pytest.raises(ProviderError) as caught:
        ask(adapter)
    assert "used up" in str(caught.value)
    assert caught.value.retryable is False


def test_the_cost_is_zero_and_nothing_is_billed(tmp_path):
    response = ask(FixedAdapter(write(tmp_path, ["hello"])))
    assert response.cost_usd == 0.0 and response.tokens_input == 0


@pytest.mark.parametrize(
    "data",
    [
        "{not json",
        '"just text"',
        [1, 2],
        [{"text": "x", "extra": 1}],
        [{"text": 5}],
        [{"calls": "nope"}],
        [{"calls": [{"name": "x"}]}],
        [{"calls": [{"name": "x", "arguments": "not an object"}]}],
        [{"calls": [{"name": "x", "arguments": {}, "extra": 1}]}],
        [{"calls": [{"name": 7, "arguments": {}}]}],
    ],
)
def test_a_hostile_or_wrong_file_is_refused_with_its_name(tmp_path, data):
    path = write(tmp_path, data)
    with pytest.raises(FixedRepliesError) as caught:
        load(path)
    assert "replies.json" in str(caught.value) or "cannot be read" in str(caught.value)


def test_a_file_that_is_not_utf8_is_refused(tmp_path):
    path = tmp_path / "replies.json"
    path.write_bytes(b"\xff\xfe[]")
    with pytest.raises(FixedRepliesError):
        load(path)


def test_a_file_that_is_too_big_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(fixed, "MAX_BYTES", 10)
    with pytest.raises(FixedRepliesError):
        load(write(tmp_path, ["x" * 50]))


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(FixedRepliesError):
        load(tmp_path / "missing.json")


def test_the_real_gateway_routes_fixed_and_never_falls_back_to_a_paid_model(tmp_path):
    path = write(tmp_path, ["from the file"])
    gateway = AIGateway()
    name = f"fixed:{path}"
    assert gateway.resolve_provider_for_model(name) == "fixed"
    assert gateway.is_known_model(name) is True
    assert gateway._fallbacks(name, None) == []
    assert gateway._chosen_fallbacks(name) == [
        m for m in gateway.fallback_models if gateway._stays_here(m)
    ]
    response = asyncio.run(
        gateway.execute_request(GatewayRequest(prompt="hi", model_name=name, max_attempts=1))
    )
    assert response.text == "from the file"
    with pytest.raises(RuntimeError, match="used up"):
        asyncio.run(
            gateway.execute_request(GatewayRequest(prompt="again", model_name=name, max_attempts=1))
        )
