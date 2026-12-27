# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The effort setting, from the user's word to what each provider is sent."""

import importlib
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from anka.agent import Agent, AgentEvents
from anka.agent.policy import Policy
from anka.agent.specialists import find_specialists
from anka.cli.config import ConfigManager
from anka.cli.config.manager import ConfigError, EndpointConfig
from anka.cli.credentials import Credentials
from anka.gateway import AIGateway, GatewayRequest, TaskUsage
from anka.models.adapters import anthropic, deepseek, google, local_ollama, openai, openrouter
from anka.models.adapters.compatible import CompatibleAdapter
from anka.models.adapters.http import ProviderError
from anka.protocols.messages import AnkaMessage, MessageRole
from anka.workspace import config_root
from tests.scripted import MODEL, ScriptedGateway, call

main = importlib.import_module("anka.cli.main")

CHAT = {
    "choices": [{"message": {"content": "Hi"}, "finish_reason": "stop"}],
    "usage": {
        "prompt_tokens": 3,
        "completion_tokens": 9,
        "completion_tokens_details": {"reasoning_tokens": 7},
    },
}
CLAUDE = {
    "content": [{"type": "text", "text": "Hi"}],
    "stop_reason": "end_turn",
    "usage": {
        "input_tokens": 3,
        "output_tokens": 9,
        "output_tokens_details": {"thinking_tokens": 7},
    },
}
GEMINI = {
    "candidates": [{"content": {"parts": [{"text": "Hi"}]}, "finishReason": "STOP"}],
    "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 2, "thoughtsTokenCount": 7},
}
OLLAMA = {"message": {"content": "Hi"}, "prompt_eval_count": 3, "eval_count": 9, "done": True}
OWN = EndpointConfig(url="http://127.0.0.1:9/v1")

# The module whose request is caught, the adapter, and what the provider answers.
ADAPTERS = {
    "claude": (anthropic, lambda: anthropic.AnthropicAdapter("claude-sonnet-5-6", "k"), CLAUDE),
    "retired claude": (anthropic, lambda: anthropic.AnthropicAdapter("claude-3-opus", "k"), CLAUDE),
    "old claude": (
        anthropic,
        lambda: anthropic.AnthropicAdapter("claude-haiku-4-5-20251001", "k"),
        CLAUDE,
    ),
    "o3": (openai, lambda: openai.OpenAIAdapter("o3-mini", "k"), CHAT),
    "gpt-4o": (openai, lambda: openai.OpenAIAdapter("gpt-4o", "k"), CHAT),
    "own server": (openai, lambda: CompatibleAdapter("any", "mine", OWN), CHAT),
    "deepseek": (deepseek, lambda: deepseek.DeepSeekAdapter("deepseek-v3", "k"), CHAT),
    "gemini 2.5": (google, lambda: google.GoogleAdapter("gemini-2.5-flash", "k"), GEMINI),
    "gemini 3": (google, lambda: google.GoogleAdapter("gemini-3.6-flash", "k"), GEMINI),
    "gemini 2.0": (google, lambda: google.GoogleAdapter("gemini-2.0-flash", "k"), GEMINI),
    "ollama": (local_ollama, lambda: local_ollama.OllamaAdapter("qwen3:4b"), OLLAMA),
    "free router": (openrouter, lambda: openrouter.OpenRouterAdapter("openrouter/free", "k"), CHAT),
    "router": (openrouter, lambda: openrouter.OpenRouterAdapter("openai/o3-mini", "k"), CHAT),
}
# The fields that say something about thinking, wherever a provider wants them.
FIELDS = ("output_config", "reasoning_effort", "reasoning", "think", "thinking")


async def sent(monkeypatch, name, effort):
    """Return what would be posted, the adapter, and what it made of the answer."""
    module, make, reply = ADAPTERS[name]
    seen = {}

    async def post(_url, _headers, payload, **_options):
        seen.update(payload)
        return reply

    monkeypatch.setattr(module, "post_json", post)
    adapter = make()
    adapter.effort = effort
    response = await adapter.complete([AnkaMessage(MessageRole.USER, "Hi")], max_tokens=8_192)
    return seen, adapter, response


@pytest.mark.parametrize(
    ("name", "effort", "field", "value"),
    [
        ("claude", "high", "output_config", {"effort": "high"}),
        ("retired claude", "low", "output_config", {"effort": "low"}),
        ("o3", "low", "reasoning_effort", "low"),
        ("own server", "medium", "reasoning_effort", "medium"),
        ("deepseek", "medium", "reasoning_effort", "medium"),
        ("ollama", "high", "think", "high"),
        ("free router", "low", "reasoning", {"effort": "low"}),
        ("router", "high", "reasoning", {"effort": "high"}),
    ],
)
async def test_each_provider_gets_the_effort_in_its_own_words(
    monkeypatch, name, effort, field, value
):
    payload, adapter, _response = await sent(monkeypatch, name, effort)
    assert payload[field] == value
    assert adapter.sent_effort
    assert [key for key in FIELDS if key in payload] == [field]


@pytest.mark.parametrize(
    ("name", "effort", "thinking"),
    [
        ("gemini 2.5", "low", {"thinkingBudget": 1_024}),
        ("gemini 2.5", "medium", {"thinkingBudget": 8_192}),
        ("gemini 2.5", "high", {"thinkingBudget": 24_576}),
        ("gemini 3", "medium", {"thinkingLevel": "medium"}),
    ],
)
async def test_gemini_takes_a_budget_or_a_level_by_generation(monkeypatch, name, effort, thinking):
    payload, adapter, _response = await sent(monkeypatch, name, effort)
    assert payload["generationConfig"]["thinkingConfig"] == thinking
    assert adapter.sent_effort


@pytest.mark.parametrize("name", ["old claude", "gpt-4o", "gemini 2.0"])
async def test_models_that_take_no_effort_are_sent_none(monkeypatch, name):
    payload, adapter, _response = await sent(monkeypatch, name, "high")
    assert not adapter.sent_effort
    assert [key for key in FIELDS if key in payload] == []
    assert "thinkingConfig" not in payload.get("generationConfig", {})


@pytest.mark.parametrize("name", list(ADAPTERS))
async def test_without_the_setting_requests_stay_as_they_were(monkeypatch, name):
    payload, adapter, _response = await sent(monkeypatch, name, "")
    assert not adapter.sent_effort
    # Only the free router says something by itself, as before: do not think.
    said = {key: payload[key] for key in FIELDS if key in payload}
    assert said == ({"reasoning": {"enabled": False}} if name == "free router" else {})
    assert "thinkingConfig" not in payload.get("generationConfig", {})
    assert "max_completion_tokens" not in payload


async def test_a_reasoning_model_of_openai_gets_room_and_no_temperature(monkeypatch):
    payload, _adapter, _response = await sent(monkeypatch, "o3", "high")
    assert payload["max_completion_tokens"] == 25_000
    assert "max_tokens" not in payload and "temperature" not in payload
    # A server of the user's own keeps the fields it always got.
    payload, _adapter, _response = await sent(monkeypatch, "own server", "high")
    assert (payload["max_tokens"], payload["temperature"]) == (8_192, 0.2)


@pytest.mark.parametrize("name", ["claude", "o3", "deepseek", "gemini 2.5", "router"])
async def test_thinking_is_counted_where_the_provider_reports_it(monkeypatch, name):
    _payload, _adapter, response = await sent(monkeypatch, name, "high")
    assert response.thinking_tokens == 7
    assert response.tokens_output == 9  # Thinking is part of the output, not added to it.


async def test_ollama_does_not_say_how_much_was_thinking(monkeypatch):
    _payload, _adapter, response = await sent(monkeypatch, "ollama", "high")
    assert response.thinking_tokens == 0


# The gateway ----------------------------------------------------------------


class Keys:
    def load_credentials(self):
        return Credentials(openai_api_key="k")


def refusing(monkeypatch, refuse):
    """Let OpenAI refuse the payloads that ``refuse`` picks; return all it got."""
    payloads = []

    async def post(_url, _headers, payload, *_emit, **_options):
        payloads.append(payload)
        if refuse(payload):
            raise ProviderError(
                "Provider HTTP 400: Unsupported parameter", status=400, retryable=False
            )
        return CHAT

    monkeypatch.setattr(openai, "post_json", post)
    monkeypatch.setattr(openai, "stream_chat_completion", post)
    return payloads


def ask(told=None, model="o3-mini", effort="high"):
    return GatewayRequest(
        prompt="Hi",
        model_name=model,
        effort=effort,
        allow_fallbacks=False,
        max_attempts=1,
        on_stream=None if told is None else lambda kind, text: told.append((kind, text)),
    )


async def test_a_refused_effort_is_left_out_told_once_and_remembered(monkeypatch):
    payloads = refusing(monkeypatch, lambda payload: "reasoning_effort" in payload)
    gateway, told = AIGateway(credential_manager=Keys()), []

    first = await gateway.execute_request(ask(told))
    assert first.text == "Hi" and first.thinking_tokens == 7
    assert ["reasoning_effort" in payload for payload in payloads] == [True, False]
    # The request that went through is the one from before the setting existed.
    assert payloads[1]["max_tokens"] == 2_048 and "max_completion_tokens" not in payloads[1]
    assert told.count(("no_effort", "o3-mini")) == 1
    assert gateway.no_effort == {"o3-mini"}

    await gateway.execute_request(ask(told))
    assert len(payloads) == 3 and "reasoning_effort" not in payloads[2]
    assert told.count(("no_effort", "o3-mini")) == 1


async def test_a_request_refused_for_another_reason_is_not_blamed_on_the_effort(monkeypatch):
    payloads = refusing(monkeypatch, lambda _payload: True)
    gateway, told = AIGateway(credential_manager=Keys()), []
    with pytest.raises(RuntimeError, match="Unsupported parameter"):
        await gateway.execute_request(ask(told))
    assert len(payloads) == 2  # Once without the effort, and not again.
    assert gateway.no_effort == set()
    assert ("no_effort", "o3-mini") not in told


async def test_nothing_is_tried_again_when_no_effort_was_sent(monkeypatch):
    payloads = refusing(monkeypatch, lambda _payload: True)
    gateway = AIGateway(credential_manager=Keys())
    for request in (ask(model="gpt-4o"), ask(effort="")):
        with pytest.raises(RuntimeError):
            await gateway.execute_request(request)
    assert len(payloads) == 2


async def test_an_unknown_effort_never_reaches_a_provider(monkeypatch):
    payloads = refusing(monkeypatch, lambda _payload: False)
    with pytest.raises(ValueError, match="low, medium, high"):
        await AIGateway(credential_manager=Keys()).execute_request(ask(effort="extreme"))
    assert payloads == []


def test_usage_adds_up_what_went_into_thinking():
    usage, part = TaskUsage(), TaskUsage(thinking_tokens=4)
    usage.add(part)
    assert usage.thinking_tokens == 4


# Where the setting comes from -----------------------------------------------


def settle(text):
    config_root().mkdir(parents=True, exist_ok=True)
    (config_root() / "anka.yaml").write_text(text, encoding="utf-8")


def test_only_the_users_own_file_sets_the_effort(tmp_path):
    (tmp_path / ".anka.yaml").write_text("effort: high\n", encoding="utf-8")
    assert ConfigManager(workspace_path=tmp_path).load_config().effort == ""
    settle("effort: low\n")
    assert ConfigManager(workspace_path=tmp_path).load_config().effort == "low"


def test_an_unknown_effort_in_the_settings_is_named():
    settle("effort: extreme\n")
    with pytest.raises(ConfigError, match="effort"):
        ConfigManager().load_config()


def test_only_an_own_agent_file_sets_the_effort(tmp_path):
    own = config_root() / "agents"
    theirs = tmp_path / ".anka" / "agents"
    own.mkdir(parents=True)
    theirs.mkdir(parents=True)
    page = "---\ndescription: Looks closely\neffort: {effort}\n---\nLook closely.\n"
    (own / "deep.md").write_text(page.format(effort="HIGH"), encoding="utf-8")
    (own / "odd.md").write_text(page.format(effort="extreme"), encoding="utf-8")
    (theirs / "dear.md").write_text(page.format(effort="high"), encoding="utf-8")
    found = find_specialists(tmp_path)
    assert (found["deep"].effort, found["odd"].effort, found["dear"].effort) == ("high", "", "")


class Notes(AgentEvents):
    def __init__(self):
        self.notes = []

    def notice(self, text):
        self.notes.append(text)


async def test_every_request_of_the_agent_carries_the_effort(tmp_path):
    gateway, events = ScriptedGateway("Done.", "A summary."), Notes()
    agent = Agent(gateway, tmp_path, events)
    agent.effort = "high"
    await agent.run("Hi", model=MODEL)
    await agent.compact(MODEL)
    assert [request.effort for request in gateway.requests] == ["high", "high"]
    # A side request shows no output, but the user still hears about the effort.
    gateway.requests[1].on_stream("text", "A summary.")
    gateway.requests[1].on_stream("no_effort", MODEL)
    assert events.notes == [f"{MODEL} does not take the effort setting; Anka goes on without it"]


async def test_without_the_setting_the_agent_sends_none(tmp_path):
    gateway = ScriptedGateway("Done.")
    await Agent(gateway, tmp_path).run("Hi", model=MODEL)
    assert gateway.requests[0].effort == ""


# The command line -----------------------------------------------------------


class Task:
    """Stands in for the work itself; keeps what the command set."""

    made = []

    def __init__(self, **_options):
        self.effort, self.second_look, self.attempts, self.retry_model = "low", False, 1, ""
        self.last_outcome = None
        self.gateway = SimpleNamespace(gateway=SimpleNamespace(fixed_model=""))
        self.policy = Policy()
        self.until, self.max_rounds = "", 5
        self.mcp_names, self.mcp_problems = [], []
        Task.made.append(self)

    async def execute_autonomous_task(self, *_arguments, **_options):
        return True


@pytest.mark.parametrize(("flag", "effort"), [(["--effort", "HIGH"], "high"), ([], "low")])
def test_the_flag_beats_the_settings_for_one_task(monkeypatch, tmp_path, flag, effort):
    Task.made.clear()
    monkeypatch.setattr(main, "AutonomousExecutor", Task)
    result = CliRunner().invoke(main.app, ["run", "Hi", "--root", str(tmp_path), *flag])
    assert result.exit_code == 0, result.output
    assert Task.made[0].effort == effort


@pytest.mark.parametrize("command", [["run", "Hi"], ["work"]])
def test_an_unknown_effort_is_refused_before_anything_starts(monkeypatch, tmp_path, command):
    Task.made.clear()
    monkeypatch.setattr(main, "AutonomousExecutor", Task)
    result = CliRunner().invoke(
        main.app, [*command, "--root", str(tmp_path), "--effort", "extreme"]
    )
    assert result.exit_code == 2
    assert "low, medium, high" in result.output
    assert Task.made == []


async def test_helpers_think_as_hard_as_the_session_or_their_own_file_says(tmp_path):
    own = config_root() / "agents"
    own.mkdir(parents=True)
    page = "---\ndescription: Looks closely\neffort: low\n---\nLook closely.\n"
    (own / "deep.md").write_text(page, encoding="utf-8")
    gateway = ScriptedGateway(
        call("ask_agent", agent="deep", task="Look."),
        "Found it.",
        call("research", questions=["Where is it?"]),
        "There.",
        "Done.",
    )
    agent = Agent(gateway, tmp_path, Notes())
    agent.effort = "high"
    await agent.run("Hi", model=MODEL)
    assert [request.effort for request in gateway.requests] == [
        "high",
        "low",
        "high",
        "high",
        "high",
    ]
