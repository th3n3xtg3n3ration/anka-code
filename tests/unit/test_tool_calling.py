# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tool calls on the wire: what each provider is sent and how replies are read."""

import json

import pytest

from anka.models.adapters import anthropic, deepseek, google, local_ollama, openai, openrouter
from anka.models.adapters.http import stream_chat_completion
from anka.protocols.messages import AnkaMessage, MessageRole

TOOLS = [
    {
        "name": "read_file",
        "description": "Read",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
    }
]
CALL = {"id": "c1", "name": "read_file", "arguments": {"path": "a.py"}}


def conversation(native=None):
    metadata = {"tool_calls": [CALL], **({"native": native} if native else {})}
    return [
        AnkaMessage(MessageRole.USER, "What is in a.py?"),
        AnkaMessage(MessageRole.ASSISTANT, "", metadata),
        AnkaMessage(MessageRole.TOOL, "x = 1", {"tool_call_id": "c1", "name": "read_file"}),
        AnkaMessage(MessageRole.USER, "Be brief."),
    ]


@pytest.fixture
def sent(monkeypatch):
    """Capture payloads; each test sets the reply."""
    box = {"payloads": [], "reply": {}}

    async def post(_url, _headers, payload, **_options):
        box["payloads"].append(json.loads(json.dumps(payload)))
        return box["reply"]

    for module in (anthropic, deepseek, google, local_ollama, openai, openrouter):
        monkeypatch.setattr(module, "post_json", post)
    return box


@pytest.mark.parametrize(
    "adapter",
    [
        openai.OpenAIAdapter(api_key="k"),
        deepseek.DeepSeekAdapter(api_key="k"),
        openrouter.OpenRouterAdapter(api_key="k"),
    ],
    ids=["openai", "deepseek", "openrouter"],
)
async def test_openai_compatible_round_trip(sent, adapter):
    function = {"name": "read_file", "arguments": '{"path": "b.py"}'}
    sent["reply"] = {
        "choices": [
            {"message": {"content": None, "tool_calls": [{"id": "c2", "function": function}]}}
        ]
    }
    response = await adapter.complete(conversation(), system_prompt="S", tools=TOOLS)
    assert response.tool_calls == [{"id": "c2", "name": "read_file", "arguments": {"path": "b.py"}}]
    payload = sent["payloads"][0]
    assert [m["role"] for m in payload["messages"]] == [
        "system",
        "user",
        "assistant",
        "tool",
        "user",
    ]
    assert payload["messages"][2]["tool_calls"][0]["function"]["arguments"] == '{"path": "a.py"}'
    assert payload["messages"][3]["tool_call_id"] == "c1"
    assert payload["tools"][0]["function"]["name"] == "read_file"


async def test_anthropic_sends_its_own_blocks_back_unchanged(sent):
    blocks = [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "tool_use", "id": "c1", "name": "read_file", "input": {"path": "a.py"}},
    ]
    sent["reply"] = {
        "content": blocks,
        "stop_reason": "tool_use",
        "usage": {
            "input_tokens": 1_000_000,
            "cache_read_input_tokens": 1_000_000,
            "output_tokens": 0,
        },
    }
    adapter = anthropic.AnthropicAdapter(model_name="claude-sonnet-5-6", api_key="k")
    response = await adapter.complete(
        conversation({"provider": "anthropic", "content": blocks}), tools=TOOLS
    )
    messages = sent["payloads"][0]["messages"]
    assert messages[1] == {"role": "assistant", "content": blocks}
    # The result and the user's remark belong to one turn.
    assert [block["type"] for block in messages[2]["content"]] == ["tool_result", "text"]
    assert response.native == {"provider": "anthropic", "content": blocks}
    assert response.tool_calls == [CALL]
    # Sonnet 5.6 reads a cache at 0.05 of its input price on the pricing page (was one 0.1 for all).
    assert response.cost_usd == pytest.approx(2.0 * 1.05)


async def test_another_providers_blocks_are_rebuilt(sent):
    sent["reply"] = {"content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn"}
    adapter = anthropic.AnthropicAdapter(api_key="k")
    await adapter.complete(conversation({"provider": "gemini", "content": []}), tools=TOOLS)
    assert sent["payloads"][0]["messages"][1]["content"] == [
        {"type": "tool_use", "id": "c1", "name": "read_file", "input": {"path": "a.py"}}
    ]


async def test_gemini_and_ollama_round_trip(sent):
    sent["reply"] = {
        "candidates": [
            {"content": {"parts": [{"functionCall": {"name": "read_file", "args": {"path": "b"}}}]}}
        ]
    }
    response = await google.GoogleAdapter(api_key="k").complete(conversation(), tools=TOOLS)
    assert response.tool_calls[0]["arguments"] == {"path": "b"}
    contents = sent["payloads"][0]["contents"]
    assert [item["role"] for item in contents] == ["user", "model", "user"]
    assert contents[2]["parts"][0]["functionResponse"]["name"] == "read_file"

    function = {"name": "read_file", "arguments": {"path": "b"}}
    sent["reply"] = {"message": {"content": "", "tool_calls": [{"function": function}]}}
    response = await local_ollama.OllamaAdapter("qwen3:4b").complete(conversation(), tools=TOOLS)
    assert response.tool_calls[0]["arguments"] == {"path": "b"} and response.tool_calls[0]["id"]
    sent_call = sent["payloads"][1]["messages"][1]["tool_calls"][0]
    assert sent_call["function"]["arguments"] == {"path": "a.py"}


async def test_streamed_calls_are_assembled(monkeypatch):
    async def stream(_url, _headers, _payload, on_chunk, **_options):
        def delta(index, **function):
            return {"choices": [{"delta": {"tool_calls": [{"index": index, **function}]}}]}

        on_chunk(delta(0, id="a", function={"name": "read_file", "arguments": ""}))
        on_chunk(delta(0, function={"arguments": '{"path":'}))
        on_chunk(delta(1, id="b", function={"name": "search", "arguments": '{"tex'}))
        on_chunk(delta(0, function={"arguments": '"a.py"}'}))
        on_chunk({"choices": [{"delta": {}, "finish_reason": "length"}]})

    monkeypatch.setattr("anka.models.adapters.http.stream_json", stream)
    events = []
    result = await stream_chat_completion(
        "u", {}, {}, lambda kind, text: events.append((kind, text))
    )
    monkeypatch.setattr(openai, "stream_chat_completion", lambda *_a, **_k: _value(result))
    adapter = openai.OpenAIAdapter(api_key="k")
    adapter.on_stream = lambda *_event: None
    calls = (await adapter.complete([AnkaMessage(MessageRole.USER, "x")], tools=TOOLS)).tool_calls
    assert calls[0]["arguments"] == {"path": "a.py"}
    assert "cut off" in calls[1]["error"]  # Reported to the model instead of being run.
    assert ("tool", "read_file") in events and ("tool", "search") in events


async def _value(value):
    return value


@pytest.mark.parametrize(
    "model, asked", [("anthropic/claude-sonnet-5.6", True), ("deepseek/deepseek-v3", False)]
)
async def test_claude_behind_openrouter_is_asked_to_cache(sent, model, asked):
    sent["reply"] = {"choices": [{"message": {"content": "ok"}}]}
    adapter = openrouter.OpenRouterAdapter(model, api_key="k")
    await adapter.complete(conversation(), system_prompt="S", tools=TOOLS)
    assert ("cache_control" in sent["payloads"][0]) is asked
