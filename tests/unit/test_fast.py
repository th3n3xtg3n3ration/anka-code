# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Fast mode: a paid speed some Claude models offer. The price is the one the docs give, shown first."""

from types import SimpleNamespace

import pytest

from anka.gateway import AIGateway, GatewayRequest
from anka.gateway.base import GatewayResponse
from anka.gateway.metering import TaskUsage
from anka.models import fast
from anka.models.adapters import anthropic
from anka.models.adapters.anthropic import AnthropicAdapter
from anka.protocols.messages import AnkaMessage, MessageRole

CLAUDE = {
    "content": [{"type": "text", "text": "Hi"}],
    "stop_reason": "end_turn",
    "usage": {"input_tokens": 3, "output_tokens": 9, "speed": "fast"},
}


def sent(monkeypatch, model, speed, reply=CLAUDE):
    """Return the payload and headers posted, the adapter, and what it answered."""
    seen = {}

    async def post(_url, headers, payload, **_options):
        seen.update(payload=payload, headers=headers)
        return reply

    monkeypatch.setattr(anthropic, "post_json", post)
    adapter = AnthropicAdapter(model, "k")
    adapter.speed = speed
    return seen, adapter


async def answer(adapter):
    return await adapter.complete([AnkaMessage(MessageRole.USER, "Hi")], max_tokens=8_192)


def test_the_docs_prices_are_the_ones_the_table_holds():
    # Read from the pricing page for this change: normal input and output, then fast.
    assert fast.FAST_PRICES["claude-opus-5-6"] == (4, 20, 8, 40)
    assert fast.FAST_PRICES["claude-fable-5-2"] == (8, 40, 16, 80)
    assert fast.FAST_PRICES["claude-opus-5"] == (5, 25, 10, 50)
    assert fast.fast_price("claude-sonnet-5-6") is None


async def test_fast_mode_is_sent_with_its_beta_header_and_billed_fast(monkeypatch):
    seen, adapter = sent(monkeypatch, "claude-opus-5-6", "fast")
    response = await answer(adapter)
    assert seen["payload"]["speed"] == "fast"
    assert seen["headers"]["anthropic-beta"] == fast.FAST_BETA
    assert adapter.sent_speed is True
    # 3 input at 8 and 9 output at 40 per million, not at the normal 4 and 20.
    assert response.cost_usd == pytest.approx(3 * 8 / 1e6 + 9 * 40 / 1e6)


async def test_a_model_without_fast_mode_sends_nothing_about_it(monkeypatch):
    seen, adapter = sent(
        monkeypatch,
        "claude-sonnet-5-6",
        "fast",
        reply={**CLAUDE, "usage": {"input_tokens": 3, "output_tokens": 9}},
    )
    await answer(adapter)
    assert "speed" not in seen["payload"]
    assert "anthropic-beta" not in seen["headers"]
    assert adapter.sent_speed is False


async def test_the_normal_speed_sends_nothing(monkeypatch):
    seen, adapter = sent(monkeypatch, "claude-opus-5-6", "")
    await answer(adapter)
    assert "speed" not in seen["payload"]
    assert "anthropic-beta" not in seen["headers"]


async def test_an_answer_not_marked_fast_is_billed_at_the_normal_price(monkeypatch):
    # The price follows what the provider says it did, not what was asked.
    standard = {**CLAUDE, "usage": {"input_tokens": 3, "output_tokens": 9, "speed": "standard"}}
    seen, adapter = sent(monkeypatch, "claude-opus-5-6", "fast", reply=standard)
    response = await answer(adapter)
    assert response.cost_usd == pytest.approx(3 * 4 / 1e6 + 9 * 20 / 1e6)


async def test_the_budget_counts_the_fast_price(monkeypatch):
    _seen, adapter = sent(monkeypatch, "claude-fable-5-2", "fast")
    usage = TaskUsage()
    reply = await answer(adapter)
    # The router turns the adapter's answer into a gateway response; the budget reads that.
    usage.record(
        GatewayResponse(
            text=reply.content,
            model_name=reply.model_name,
            prompt_tokens=reply.tokens_input,
            completion_tokens=reply.tokens_output,
            cost_usd=reply.cost_usd,
        )
    )
    assert usage.cost_usd == pytest.approx(3 * 16 / 1e6 + 9 * 80 / 1e6)


async def test_the_router_hands_the_speed_to_the_adapter(monkeypatch):
    gateway = AIGateway()
    made = SimpleNamespace(effort="", speed="", schema=None, think_refused=False)
    monkeypatch.setattr(gateway, "_make_adapter", lambda _model, _creds: made)

    async def complete(adapter, _request):
        assert adapter.speed == "fast"
        return SimpleNamespace()

    monkeypatch.setattr(gateway, "_complete", complete)
    request = GatewayRequest(prompt="Hi", model_name="claude-opus-5-6", speed="fast")
    await gateway._invoke_model_adapter(request, None)


async def test_a_speed_that_is_not_known_never_leaves_the_gateway():
    gateway = AIGateway()
    request = GatewayRequest(prompt="Hi", model_name="claude-opus-5-6", speed="turbo")
    with pytest.raises(ValueError, match="speed must be fast or empty"):
        await gateway.execute_request(request)


class FakeScreen:
    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    async def choose_async(self, question, options, default):
        self.asked.append(question)
        return self.answer


class FakeConsole:
    def __init__(self):
        self.lines = []

    def print(self, text):
        self.lines.append(text)


def stand_in(model, answer):
    """The shell's own fast-mode question, run on a stand-in with the parts it reads."""
    from anka.cli.shell import AnkaInteractiveShell

    shell = SimpleNamespace(
        speed="",
        agent=SimpleNamespace(speed=""),
        screen=FakeScreen(answer),
        console=FakeConsole(),
        _model_name=lambda: model,
    )
    return shell, AnkaInteractiveShell._ask_fast


async def test_a_model_without_fast_mode_says_so_and_changes_nothing():
    shell, ask = stand_in("claude-sonnet-5-6", "yes")
    await ask(shell)
    assert shell.speed == "" and shell.agent.speed == ""
    assert shell.screen.asked == []
    assert "has no fast mode; nothing changed" in shell.console.lines[0]


async def test_the_prices_are_shown_first_and_a_yes_turns_fast_on():
    shell, ask = stand_in("claude-opus-5-6", "yes")
    await ask(shell)
    question = shell.screen.asked[0]
    assert "$8 in and $40 out" in question and "instead of $4 and $20" in question
    assert shell.speed == "fast" and shell.agent.speed == "fast"


async def test_a_no_keeps_the_normal_speed():
    shell, ask = stand_in("claude-opus-5-6", "no")
    await ask(shell)
    assert shell.speed == "" and shell.agent.speed == ""


async def test_each_switch_on_asks_again(monkeypatch):
    shell, ask = stand_in("claude-opus-5-6", "yes")
    await ask(shell)
    await ask(shell)
    assert len(shell.screen.asked) == 2


@pytest.mark.parametrize(
    ("model", "factor"),
    [
        ("claude-fable-5-2", 0.025),
        ("claude-opus-5-6", 0.05),
        ("claude-sonnet-5-5", 0.05),
        ("claude-fable-5", 0.1),  # Fable 5 (not 5.1 or 5.2) is on the standard 0.1x.
        ("claude-haiku-5-5", 0.1),
    ],
)
def test_a_cache_read_costs_the_factor_the_pricing_page_gives(model, factor):
    assert anthropic.cache_read_factor(model) == factor
