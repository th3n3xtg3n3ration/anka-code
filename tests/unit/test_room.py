# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A small local model: one window, what it is sent fits it, a short tool list, and code hints."""

import json

import pytest

from anka.agent import engine
from anka.agent.engine import TurnReport
from anka.agent.symbols import CodeMap
from anka.models.adapters import local_ollama
from anka.protocols.messages import AnkaMessage, MessageRole
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, project  # noqa: F401  (the fixture)

LOCAL = "ollama/qwen3:4b"
SHORT_LIST = {"list_files", "search", "read_file", "edit_file", "write_file", "run_command"}
OPTIONAL = {"delete_file", "rename_symbol", "fetch_url", "ask_user"}
TOOL = {
    "name": "read_file",
    "description": "Read",
    "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
}


@pytest.fixture
def sent(monkeypatch):
    payloads = []

    async def post(_url, _headers, payload, **_options):
        payloads.append(json.loads(json.dumps(payload)))
        return {"message": {"content": "ok"}}

    monkeypatch.setattr(local_ollama, "post_json", post)
    return payloads


# One window for every request --------------------------------------------------


async def test_a_local_model_has_one_window_with_and_without_tools(sent):
    adapter = local_ollama.OllamaAdapter("qwen3:4b")
    question = [AnkaMessage(MessageRole.USER, "Hi")]
    await adapter.complete(question)
    await adapter.complete(question, tools=[TOOL])
    assert [payload["options"]["num_ctx"] for payload in sent] == [32_000, 32_000]


# What is sent fits the window --------------------------------------------------


async def test_a_summary_fits_the_window_beside_its_answer_and_prompt(project):  # noqa: F811
    agent, gateway, _events = make(project, "The summary.", window=8_000)
    agent.messages = [
        AnkaMessage(MessageRole.USER, "word " * 40_000),
        AnkaMessage(MessageRole.ASSISTANT, "ok"),
    ]
    await agent.compact(LOCAL)
    summary = gateway.requests[0]
    assert summary.max_tokens == engine.summary_tokens(8_000)
    assert len(summary.prompt) + len(summary.system_prompt) <= (8_000 - summary.max_tokens) * 3


async def test_the_system_prompt_and_the_tools_count_towards_the_window(project):  # noqa: F811
    agent, gateway, _events = make(project, "The summary.", window=10_000)
    agent.messages = [
        AnkaMessage(MessageRole.USER, "hi"),
        AnkaMessage(MessageRole.ASSISTANT, "ok"),
        AnkaMessage(MessageRole.USER, "more"),
    ]
    agent.system_prompt = "s" * 32_000  # About 8,000 tokens, which is over 70% of the window.
    await agent._compact_if_needed(LOCAL, "more", TurnReport())
    assert len(gateway.requests) == 1


def conversation_with_results(size, steps=15):
    messages = [AnkaMessage(MessageRole.USER, "read everything")]
    for number in range(steps):
        messages.append(AnkaMessage(MessageRole.ASSISTANT, f"step {number}", {"tool_calls": []}))
        messages.append(
            AnkaMessage(
                MessageRole.TOOL,
                "x" * size,
                {"tool_call_id": str(number), "name": "read_file"},
            )
        )
    return messages


async def test_a_small_window_leaves_old_results_out_sooner(project):  # noqa: F811
    small, _gateway, _events = make(project, window=32_000)
    small.messages = conversation_with_results(12_000)
    assert any("left out here" in item.content for item in small._to_send(LOCAL))

    large, _gateway, _events = make(project, window=100_000)
    large.messages = conversation_with_results(12_000)
    assert not any("left out here" in item.content for item in large._to_send(LOCAL))


# The short tool list ---------------------------------------------------------------


async def test_a_small_local_model_is_offered_the_short_list(project):  # noqa: F811
    agent, gateway, _events = make(project, "Done.", window=32_000)
    await agent.run("fix the total of the cart", model=LOCAL)
    names = {tool["name"] for tool in gateway.requests[0].tools}
    assert SHORT_LIST | {"code_map", "update_plan"} <= names
    assert not OPTIONAL & names


async def test_cloud_models_and_large_windows_are_offered_every_tool(project):  # noqa: F811
    agent, gateway, _events = make(project, "Done.", window=32_000)
    await agent.run("fix the total of the cart", model=MODEL)
    assert OPTIONAL <= {tool["name"] for tool in gateway.requests[0].tools}

    agent, gateway, _events = make(project, "Done.", window=100_000)
    await agent.run("fix the total of the cart", model=LOCAL)
    assert OPTIONAL <= {tool["name"] for tool in gateway.requests[0].tools}


@pytest.mark.parametrize(
    ("text", "mode", "tool"),
    [
        ("delete the old helper file", "ask", "delete_file"),
        ("rename total to sum_all", "ask", "rename_symbol"),
        ("read the docs at https://example.com/x", "ask", "fetch_url"),
        ("Which total should I use?", "ask", "ask_user"),
        ("make a plan for the total", "plan", "ask_user"),
    ],
)
async def test_a_request_or_mode_that_needs_a_tool_offers_it(project, text, mode, tool):  # noqa: F811
    agent, gateway, _events = make(project, "Done.", window=32_000)
    await agent.run(text, model=LOCAL, mode=mode)
    names = {item["name"] for item in gateway.requests[0].tools}
    assert tool in names


async def test_a_left_out_tool_called_by_name_still_runs(project):  # noqa: F811
    agent, gateway, _events = make(
        project, call("delete_file", path="missing.txt"), "Done.", window=32_000
    )
    await agent.run("fix the total of the cart", model=LOCAL)
    results = gateway.results()
    assert results and "unknown tool" not in results[0]
    assert "missing.txt" in results[0]


# Hints from the code map -----------------------------------------------------------


@pytest.fixture
def code(tmp_path):
    (tmp_path / "cart.py").write_text(
        "def total(items):\n    return 0\n\n\ndef calculate_total(x):\n    return 1\n"
    )
    (tmp_path / "tax.py").write_text("class Tax:\n    def rate(self):\n        return 1\n")
    return CodeMap(tmp_path), ["cart.py", "tax.py"]


def test_exact_names_come_first_then_words_of_names(code):
    found, files = code
    lines = found.request_hints("The total is wrong for the tax", files)
    assert lines[:2] == ["cart.py:1: def total(items)", "tax.py:1: class Tax"]
    assert "cart.py:5: def calculate_total(x)" in lines


def test_turkish_words_match_too(code):
    found, files = code
    assert found.request_hints("cart dosyasındaki total yanlış", files)[0] == (
        "cart.py:1: def total(items)"
    )


def test_common_words_and_unknown_words_give_nothing(code):
    found, files = code
    assert found.request_hints("please fix this", files) == []
    assert found.request_hints("hello there", files) == []


def test_at_most_twelve_short_lines_are_given(tmp_path):
    source = "".join(f"def total_{number}():\n    return {number}\n\n" for number in range(30))
    (tmp_path / "many.py").write_text(source)
    lines = CodeMap(tmp_path).request_hints("total", ["many.py"])
    assert len(lines) == 12 and sum(len(line) for line in lines) <= 1_200


async def test_the_first_message_of_a_request_carries_the_hints(project):  # noqa: F811
    agent, gateway, _events = make(project, "Done.", window=100_000)
    await agent.run("the total is wrong", model=MODEL)
    first = gateway.requests[0].messages[0].content
    assert first.startswith("the total is wrong")
    assert "Hints found by name" in first and "cart.py:1: def total(items)" in first
