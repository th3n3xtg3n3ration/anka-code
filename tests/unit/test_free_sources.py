# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Free model sources take over from each other; only agreed sources and free ids are used."""

import datetime as dt
import json
import random
import time

import pytest

from anka.cli.config.manager import EndpointConfig
from anka.cli.credentials import Credentials
from anka.gateway import AIGateway, GatewayRequest, GatewayResponse, free, router
from anka.models.adapters import http
from anka.models.adapters.http import ProviderError
from anka.models.adapters.openai import OpenAIAdapter
from anka.models.base import ModelCapabilities, ModelResponse
from anka.protocols.messages import AnkaMessage, MessageRole

DAILY = "Provider HTTP 429: Rate limit exceeded: free-models-per-day"
ALL_KEYS = dict(
    openrouter_api_key="or-key",
    gemini_api_key="gm-key",
    groq_api_key="gq-key",
    zai_api_key="zi-key",
    anthropic_api_key="paid-key",
    openai_api_key="paid-key",
    deepseek_api_key="paid-key",
)


class StaticCredentialManager:
    def __init__(self, credentials):
        self.credentials = credentials

    def load_credentials(self):
        return self.credentials


def utc(*parts):
    return dt.datetime(*parts, tzinfo=dt.timezone.utc).timestamp()


def gateway_with(monkeypatch, failing=(), agreed=("gemini",), **keys):
    """A gateway whose models answer, except those named in ``failing``, which are used up."""
    monkeypatch.setattr(router, "list_local_models", lambda _host: [])
    free.save_agreed(agreed, free.agreed_path())
    gateway = AIGateway(credential_manager=StaticCredentialManager(Credentials(**keys)))
    seen = []

    async def invoke(request, _credentials):
        seen.append((request.model_name, request.messages, request.tools))
        if request.model_name in failing:
            raise ProviderError(DAILY, status=429, reset_at=None)
        return GatewayResponse(text="ok", model_name=request.model_name)

    gateway._invoke_model_adapter = invoke
    return gateway, seen


def free_request(**options):
    options.setdefault("prompt", "hello")
    return GatewayRequest(model_name=router.FREE_MODEL, **options)


def test_the_table_holds_free_models_of_known_providers_only():
    providers = {source.provider for source in free.SOURCES}
    assert providers <= {"openrouter", "gemini", "groq", "zai", "cloudflare"}
    names = [item.id for source in free.SOURCES for item in source.models]
    assert len(names) == len(set(names))
    gateway = AIGateway(credential_manager=StaticCredentialManager(Credentials()))
    for source in free.SOURCES:
        for item in source.models:
            assert gateway.resolve_provider_for_model(item.id) == source.provider
            assert gateway.is_known_model(item.id)


def test_a_paid_key_never_brings_a_paid_model_into_the_chain(monkeypatch):
    gateway, _seen = gateway_with(
        monkeypatch, agreed=[s.provider for s in free.SOURCES], **ALL_KEYS
    )
    chain = gateway._free_chain(gateway.cred_mgr.load_credentials())
    assert chain and set(chain) <= set(free.model_providers())
    assert "cloudflare" not in {free.source_of(name).provider for name in chain}


def test_pacific_midnight_follows_us_daylight_saving():
    # Winter: Pacific is 8 hours behind UTC; summer: 7 hours.
    assert free.midnight_utc("pacific", dt.date(2026, 12, 26)) == dt.datetime(
        2026, 12, 26, 8, tzinfo=dt.timezone.utc
    )
    assert free.midnight_utc("pacific", dt.date(2026, 7, 1)) == dt.datetime(
        2026, 7, 1, 7, tzinfo=dt.timezone.utc
    )
    # 8 March 2026 is the second Sunday: its midnight is still standard time.
    assert not free.pacific_is_summer(dt.date(2026, 3, 8))
    assert free.pacific_is_summer(dt.date(2026, 3, 9))
    # 1 November 2026 is the first Sunday: its midnight is still daylight time.
    assert free.pacific_is_summer(dt.date(2026, 11, 1))
    assert not free.pacific_is_summer(dt.date(2026, 11, 2))


@pytest.mark.parametrize(
    "rule, now, expected",
    [
        ("utc", utc(2026, 12, 26, 23, 59), utc(2026, 12, 27)),
        ("utc", utc(2026, 12, 26, 0, 0), utc(2026, 12, 27)),
        ("pacific", utc(2026, 12, 26, 7, 59), utc(2026, 12, 26, 8)),
        ("pacific", utc(2026, 12, 26, 8, 0), utc(2026, 12, 27, 8)),
        ("pacific", utc(2026, 7, 1, 6, 0), utc(2026, 7, 1, 7)),
        ("pacific", utc(2026, 7, 1, 7, 30), utc(2026, 7, 2, 7)),
    ],
)
def test_the_next_midnight_of_the_zone(rule, now, expected):
    assert free.next_reset(rule, now) == expected


def test_a_rest_uses_the_header_then_the_table_then_half_an_hour():
    now = utc(2026, 12, 26, 12)
    openrouter = free.SOURCES[0]
    assert free.rest_until(openrouter, now, now + 600) == now + 600
    assert free.rest_until(openrouter, now, now - 5) == utc(2026, 12, 27)
    unknown = free.FreeSource("nobody", "Nobody", (free.FreeModel("x:1", "x:1"),))
    assert free.rest_until(unknown, now) == now + free.DEFAULT_REST_SECONDS


def test_the_reset_header_is_read_in_milliseconds():
    assert http._reset_at({"X-RateLimit-Reset": "1798000000000"}) == 1_798_000_000.0
    assert http._reset_at({}) is None
    assert http._reset_at({"X-RateLimit-Reset": "2m59s"}) is None


async def test_the_next_source_takes_over_in_the_middle_of_a_task(monkeypatch):
    tools = [{"name": "read_file", "description": "", "parameters": {}}]
    history = [
        AnkaMessage(role=MessageRole.USER, content="fix it"),
        AnkaMessage(role=MessageRole.ASSISTANT, content="", metadata={"tool_calls": []}),
    ]
    gateway, seen = gateway_with(
        monkeypatch, failing={router.FREE_MODEL}, openrouter_api_key="o", gemini_api_key="g"
    )
    response = await gateway.execute_request(free_request(messages=history, tools=tools))
    assert response.model_name == "free/gemini/gemini-3.8-flash"
    assert seen[0][0] == router.FREE_MODEL and seen[1][0] == "free/gemini/gemini-3.8-flash"
    # The same conversation and tools go on, so the task does not start over.
    assert seen[1][1] == history and seen[1][2] == tools


async def test_a_rest_is_remembered_by_a_new_process(monkeypatch):
    keys = dict(openrouter_api_key="o", gemini_api_key="g")
    first, _ = gateway_with(monkeypatch, failing={router.FREE_MODEL}, **keys)
    await first.execute_request(free_request())
    assert free.load_rests(free.rests_path())["openrouter"] > 0
    second, seen = gateway_with(monkeypatch, **keys)
    assert (
        await second.execute_request(free_request())
    ).model_name == "free/gemini/gemini-3.8-flash"
    assert [name for name, _m, _t in seen] == ["free/gemini/gemini-3.8-flash"]


async def test_the_state_file_never_holds_a_key(monkeypatch):
    gateway, _ = gateway_with(
        monkeypatch,
        failing={router.FREE_MODEL},
        openrouter_api_key="SECRET-OR-1",
        gemini_api_key="g",
    )
    await gateway.execute_request(free_request())
    text = free.rests_path().read_text(encoding="utf-8")
    assert "SECRET" not in text and set(json.loads(text)) == {"openrouter"}


async def test_a_source_nobody_agreed_to_is_never_asked(monkeypatch):
    gateway, seen = gateway_with(
        monkeypatch,
        failing={router.FREE_MODEL},
        agreed=(),
        openrouter_api_key="o",
        gemini_api_key="g",
    )
    with pytest.raises(RuntimeError):
        await gateway.execute_request(free_request())
    assert [name for name, _m, _t in seen] == [router.FREE_MODEL]


async def test_a_model_the_user_named_is_not_replaced_by_another_provider(monkeypatch):
    gateway, seen = gateway_with(
        monkeypatch,
        failing={"free/gemini/gemini-3.8-flash"},
        gemini_api_key="g",
        openai_api_key="o",
    )
    with pytest.raises(RuntimeError):
        await gateway.execute_request(
            GatewayRequest(prompt="x", model_name="free/gemini/gemini-3.8-flash")
        )
    assert [name for name, _m, _t in seen] == ["free/gemini/gemini-3.8-flash"]


def test_groq_is_asked_through_its_own_address(monkeypatch):
    gateway, _ = gateway_with(monkeypatch, groq_api_key="gq")
    adapter = gateway._make_adapter(
        "free/groq/openai/gpt-oss-120b", gateway.cred_mgr.load_credentials()
    )
    assert isinstance(adapter, OpenAIAdapter)
    assert adapter.api_url == free.SOURCES[2].url and adapter.api_key == "gq"
    assert adapter.model_name == "openai/gpt-oss-120b"


def test_the_source_of_a_model_is_found_by_name():
    assert free.source_of("free/gemini/gemini-3.6-flash").provider == "gemini"
    assert free.source_of("gpt-4o") is None


@pytest.mark.parametrize("answer, agreed", [("y\n", True), ("n\n", False), ("", False)])
def test_login_asks_once_and_only_a_yes_puts_the_source_in_the_chain(answer, agreed):
    from typer.testing import CliRunner

    from anka.cli.credentials import CredentialManager
    from anka.cli.main import app

    result = CliRunner().invoke(app, ["login", "--provider", "gemini", "--key", "g"], input=answer)
    assert result.exit_code == 0, result.output
    assert "Google uses free requests to improve its products" in result.output
    assert CredentialManager().get_key("gemini") == "g"
    assert ("gemini" in free.load_agreed(free.agreed_path())) is agreed


def test_a_key_stored_without_an_answer_is_not_in_the_chain(monkeypatch):
    gateway, _seen = gateway_with(
        monkeypatch, agreed=(), openrouter_api_key="o", gemini_api_key="g"
    )
    creds = Credentials(openrouter_api_key="o", gemini_api_key="g", groq_api_key="q")
    assert gateway._free_chain(creds) == [router.FREE_MODEL]
    free.record_consent("groq", True)
    assert "free/groq/openai/gpt-oss-120b" in gateway._free_chain(creds)


def test_free_ids_carry_their_provider_except_the_openrouter_router():
    for source in free.SOURCES:
        for item in source.models:
            if source.provider == "openrouter":
                assert item.id == item.api == router.FREE_MODEL
            else:
                assert item.id == f"free/{source.provider}/{item.api}"


def test_a_users_own_names_are_not_free_models(monkeypatch):
    gateway, _ = gateway_with(monkeypatch, openrouter_api_key="o")
    assert free.source_of("openai/gpt-oss-120b") is None
    assert free.source_of("gemini-3.8-flash") is None
    assert gateway.resolve_provider_for_model("openai/gpt-oss-120b") == "openrouter"
    gateway.endpoints = {"groq": EndpointConfig(url="https://example.com/v1")}
    assert gateway.resolve_provider_for_model("groq/openai/gpt-oss-120b") == "groq"


def test_an_endpoint_cannot_be_named_free():
    from pydantic import ValidationError

    from anka.cli.config.manager import AnkaCLIConfig

    assert AnkaCLIConfig(endpoints={"mine": {"url": "http://localhost:1"}})
    with pytest.raises(ValidationError, match="cannot be named free"):
        AnkaCLIConfig(endpoints={"free": {"url": "http://localhost:1"}})


def test_the_chain_model_is_asked_by_its_provider_name(monkeypatch):
    gateway, _ = gateway_with(monkeypatch, gemini_api_key="g")
    adapter = gateway._make_adapter(
        "free/gemini/gemini-3.6-flash", gateway.cred_mgr.load_credentials()
    )
    assert adapter.model_name == "gemini-3.6-flash"


def test_a_free_error_says_when_and_which_source_comes_back():
    error = free.FreeRestError(utc(2026, 12, 27, 3), "OpenRouter")
    assert isinstance(error, RuntimeError)
    assert error.label == "OpenRouter" and error.back_at == utc(2026, 12, 27, 3)
    assert "OpenRouter comes back first, at " in str(error)


def test_local_time_gives_the_date_only_beyond_a_day():
    now = utc(2026, 12, 26, 12)
    soon = now + 3_600
    assert free.local_time(soon, now) == time.strftime("%H:%M", time.localtime(soon))
    later = now + 3 * 86_400
    assert free.local_time(later, now) == time.strftime("%Y-%m-%d %H:%M", time.localtime(later))


def test_states_say_what_each_free_model_waits_for(monkeypatch):
    monkeypatch.setattr(router, "list_local_models", lambda _host: [])
    free.save_agreed(["gemini"], free.agreed_path())
    now = utc(2026, 12, 26, 12)
    creds = Credentials(openrouter_api_key="o", gemini_api_key="g", groq_api_key=None)
    by_model = {item.model: item for item in free.states(creds, now)}
    assert by_model[router.FREE_MODEL].state == free.READY
    assert by_model["free/gemini/gemini-3.8-flash"].state == free.READY
    assert by_model["free/groq/openai/gpt-oss-120b"].state == free.NO_KEY
    assert by_model["free/cloudflare/@cf/openai/gpt-oss-120b"].state == free.NO_KEY
    creds = Credentials(openrouter_api_key="o", groq_api_key="q")
    by_model = {item.model: item for item in free.states(creds, now)}
    assert by_model["free/gemini/gemini-3.8-flash"].state == free.NO_KEY
    assert by_model["free/groq/openai/gpt-oss-120b"].state == free.NOT_AGREED
    free.record_consent("groq", True)
    free.save_rests({"openrouter": now + 600}, free.rests_path())
    by_model = {item.model: item for item in free.states(creds, now)}
    assert by_model[router.FREE_MODEL].state == free.RESTING
    assert by_model[router.FREE_MODEL].back_at == now + 600
    assert by_model["free/groq/openai/gpt-oss-120b"].state == free.READY


def test_a_move_event_names_both_sources_and_why():
    event = json.loads(free.moved_event("OpenRouter", "Google Gemini", "day", 1_800.0))
    assert event == {"from": "OpenRouter", "to": "Google Gemini", "why": "day", "back_at": 1800.0}
    assert json.loads(free.moved_event("A", "B", "size", None))["back_at"] is None
    with pytest.raises(ValueError):
        free.moved_event("A", "B", "whim", None)
    assert free.FREE_MOVED == "free_moved"


MINUTE = "Provider HTTP 429: Rate limit exceeded: too many requests per minute"


def scripted_gateway(monkeypatch, plan, agreed=("gemini",), **keys):
    """A gateway whose models fail as ``plan`` says, one error per call, then answer."""
    monkeypatch.setattr(router, "list_local_models", lambda _host: [])
    free.save_agreed(agreed, free.agreed_path())
    gateway = AIGateway(credential_manager=StaticCredentialManager(Credentials(**keys)))
    seen, events = [], []

    async def invoke(request, _credentials):
        seen.append(request.model_name)
        if plan.get(request.model_name):
            raise plan[request.model_name].pop(0)
        return GatewayResponse(text="ok", model_name=request.model_name)

    gateway._invoke_model_adapter = invoke
    return gateway, seen, events


def recording(events):
    return lambda kind, text: events.append((kind, text))


async def test_a_minute_limit_moves_at_once_to_the_next_source(monkeypatch):
    plan = {router.FREE_MODEL: [ProviderError(MINUTE, status=429, retry_after=20.0)]}
    gateway, seen, events = scripted_gateway(
        monkeypatch, plan, openrouter_api_key="o", gemini_api_key="g"
    )
    before = time.time()
    request = free_request(on_stream=recording(events))
    response = await gateway.execute_request(request)
    assert response.model_name == "free/gemini/gemini-3.8-flash"
    assert seen == [router.FREE_MODEL, "free/gemini/gemini-3.8-flash"]
    assert [kind for kind, _ in events] == [free.FREE_MOVED]
    moved = json.loads(events[0][1])
    assert moved["from"] == "OpenRouter" and moved["to"] == "Google Gemini"
    assert moved["why"] == "minute" and before + 19 < moved["back_at"] <= time.time() + 20
    # A minute is kept in memory only; the state file has no part of it.
    assert "openrouter" not in free.load_rests(free.rests_path())


async def test_a_task_stays_on_the_source_it_moved_to(monkeypatch):
    plan = {router.FREE_MODEL: [ProviderError(MINUTE, status=429, retry_after=20.0)]}
    gateway, seen, _events = scripted_gateway(
        monkeypatch, plan, openrouter_api_key="o", gemini_api_key="g"
    )
    gemini = "free/gemini/gemini-3.8-flash"
    await gateway.execute_request(free_request())
    gateway._slow_until.pop(router.FREE_MODEL)  # OpenRouter is ready again...
    task = [
        AnkaMessage(role=MessageRole.USER, content="fix"),
        AnkaMessage(role=MessageRole.TOOL, content="ok"),
    ]
    await gateway.execute_request(free_request(messages=task))
    assert seen[2:] == [gemini]  # ...but the task goes on with the same model.
    await gateway.execute_request(free_request(messages=task[:1]))
    assert seen[3:] == [router.FREE_MODEL]  # A new request starts again at the first source.


async def test_a_short_minute_wait_with_nothing_else_is_waited_for(monkeypatch):
    plan = {router.FREE_MODEL: [ProviderError(MINUTE, status=429, retry_after=0.0)]}
    gateway, seen, events = scripted_gateway(monkeypatch, plan, agreed=(), openrouter_api_key="o")
    response = await gateway.execute_request(free_request(on_stream=recording(events)))
    assert response.model_name == router.FREE_MODEL
    assert seen == [router.FREE_MODEL] * 2 and events == []


async def test_a_long_minute_wait_with_nothing_else_is_a_rest(monkeypatch):
    plan = {router.FREE_MODEL: [ProviderError(MINUTE, status=429, retry_after=600.0)]}
    gateway, seen, _events = scripted_gateway(monkeypatch, plan, agreed=(), openrouter_api_key="o")
    before = time.time()
    with pytest.raises(free.FreeRestError) as caught:
        await gateway.execute_request(free_request())
    assert caught.value.label == "OpenRouter"
    assert before + 599 < caught.value.back_at <= time.time() + 600
    with pytest.raises(free.FreeRestError):
        await gateway.execute_request(free_request())
    assert seen == [router.FREE_MODEL]  # The second request is not even sent.


async def test_a_day_limit_names_when_the_source_comes_back(monkeypatch):
    plan = {router.FREE_MODEL: [ProviderError(DAILY, status=429, reset_at=None)]}
    gateway, _seen, events = scripted_gateway(
        monkeypatch, plan, openrouter_api_key="o", gemini_api_key="g"
    )
    await gateway.execute_request(free_request(on_stream=recording(events)))
    moved = json.loads(events[0][1])
    assert moved["why"] == "day" and moved["back_at"] > time.time()
    assert moved["back_at"] == pytest.approx(free.next_reset("utc", time.time()), abs=5)
    assert "replaced" not in [kind for kind, _ in events]


async def test_a_request_too_big_for_a_source_goes_to_the_next(monkeypatch):
    small = free.FreeSource(
        "openrouter", "OpenRouter", (free.FreeModel("openrouter/free", "openrouter/free", 4_000),)
    )
    monkeypatch.setattr(free, "SOURCES", (small, free.SOURCES[1]))
    gateway, seen, events = scripted_gateway(
        monkeypatch, {}, openrouter_api_key="o", gemini_api_key="g"
    )
    big = "word " * 10_000  # About 12,500 tokens, more than the small window holds.
    response = await gateway.execute_request(free_request(prompt=big, on_stream=recording(events)))
    assert response.model_name == "free/gemini/gemini-3.8-flash"
    assert seen == ["free/gemini/gemini-3.8-flash"]
    moved = json.loads(events[0][1])
    assert moved["why"] == "size" and moved["from"] == "OpenRouter"


def test_a_per_minute_token_limit_is_a_size_too(monkeypatch):
    groq = "free/groq/openai/gpt-oss-120b"
    assert router._answer_room(groq, 1_000, 2_048) == 2_048
    assert router._answer_room(groq, 5_000, 8_192) == 3_000
    assert router._answer_room(groq, 7_500, 2_048) == 0
    assert router._answer_room(groq, 7_500, 300) == 300
    assert router._answer_room(router.FREE_MODEL, 90_000, 2_048) == 2_048
    assert router._answer_room(router.FREE_MODEL, 200_000, 2_048) == 0


async def test_a_request_no_free_source_can_hold_says_so(monkeypatch):
    monkeypatch.setattr(free, "SOURCES", (free.SOURCES[0],))
    gateway, seen, _events = scripted_gateway(monkeypatch, {}, openrouter_api_key="o")
    with pytest.raises(RuntimeError, match="too long for the free models"):
        await gateway.execute_request(free_request(prompt="word " * 100_000))
    assert seen == []


async def test_a_413_means_too_big_for_this_request_only(monkeypatch):
    plan = {router.FREE_MODEL: [ProviderError("Payload too large", status=413, retryable=False)]}
    gateway, seen, events = scripted_gateway(
        monkeypatch, plan, openrouter_api_key="o", gemini_api_key="g"
    )
    response = await gateway.execute_request(free_request(on_stream=recording(events)))
    assert response.model_name == "free/gemini/gemini-3.8-flash"
    assert json.loads(events[0][1])["why"] == "size"
    assert router.FREE_MODEL not in gateway._slow_until
    assert seen == [router.FREE_MODEL, "free/gemini/gemini-3.8-flash"]


def test_the_compaction_window_is_the_largest_ready_source(monkeypatch):
    table = (
        free.FreeSource(
            "openrouter",
            "OpenRouter",
            (free.FreeModel("openrouter/free", "openrouter/free", 8_000),),
        ),
        free.FreeSource("gemini", "Google Gemini", (free.FreeModel("free/gemini/g", "g", 32_000),)),
    )
    monkeypatch.setattr(free, "SOURCES", table)
    gateway, _seen, _events = scripted_gateway(
        monkeypatch, {}, openrouter_api_key="o", gemini_api_key="g"
    )
    assert gateway.context_window(router.FREE_MODEL) == 32_000
    gateway._slow_until["free/gemini/g"] = time.time() + 600
    assert gateway.context_window(router.FREE_MODEL) == 8_000


async def test_a_refused_model_is_replaced_by_the_next_model_of_its_source(monkeypatch):
    first, second = "free/gemini/gemini-3.8-flash", "free/gemini/gemini-3.6-flash"
    plan = {first: [ProviderError("model not found", status=404, retryable=False)]}
    gateway, seen, events = scripted_gateway(monkeypatch, plan, gemini_api_key="g")
    response = await gateway.execute_request(free_request(on_stream=recording(events)))
    assert response.model_name == second
    assert seen == [first, second]
    assert events == []  # The same provider: nothing has changed for the user.
    by_model = {item.model: item.state for item in free.states(gateway.cred_mgr.load_credentials())}
    assert by_model[first] == free.NOT_AVAILABLE and by_model[second] == free.READY


async def test_a_400_that_names_the_model_is_a_refusal_too(monkeypatch):
    first = "free/gemini/gemini-3.8-flash"
    plan = {
        first: [ProviderError("gemini-3.8-flash is not supported", status=400, retryable=False)]
    }
    gateway, seen, _events = scripted_gateway(monkeypatch, plan, gemini_api_key="g")
    response = await gateway.execute_request(free_request())
    assert response.model_name == "free/gemini/gemini-3.6-flash"
    assert seen[0] == first


async def test_a_refused_source_is_remembered_for_the_day(monkeypatch):
    first = "free/gemini/gemini-3.8-flash"
    plan = {first: [ProviderError("model not found", status=404, retryable=False)]}
    gateway, _seen, _events = scripted_gateway(monkeypatch, plan, gemini_api_key="g")
    await gateway.execute_request(free_request())
    assert free.load_rests(free.rests_path())[free.REFUSED + first] > time.time()
    later, seen, _events = scripted_gateway(monkeypatch, {}, gemini_api_key="g")
    await later.execute_request(free_request())
    assert seen == ["free/gemini/gemini-3.6-flash"]


async def test_a_refusal_moves_to_the_next_source_with_its_reason(monkeypatch):
    plan = {router.FREE_MODEL: [ProviderError("model not found", status=404, retryable=False)]}
    gateway, _seen, events = scripted_gateway(
        monkeypatch, plan, openrouter_api_key="o", gemini_api_key="g"
    )
    await gateway.execute_request(free_request(on_stream=recording(events)))
    moved = json.loads(events[0][1])
    assert moved["why"] == "refused" and moved["to"] == "Google Gemini"
    assert moved["back_at"] == pytest.approx(free.next_reset("utc", time.time()), abs=5)


ACCOUNT = "0123456789abcdef0123456789abcdef"
CLOUDFLARE = "free/cloudflare/@cf/openai/gpt-oss-120b"


def test_cloudflare_needs_its_key_and_its_account_id():
    assert not Credentials(cloudflare_api_key="c").is_provider_configured("cloudflare")
    assert not Credentials(cloudflare_account_id=ACCOUNT).is_provider_configured("cloudflare")
    both = Credentials(cloudflare_api_key="c", cloudflare_account_id=ACCOUNT)
    assert both.is_provider_configured("cloudflare")


def test_the_chat_address_takes_only_a_valid_account_id():
    cloudflare, groq = free.SOURCES[-1], free.SOURCES[2]
    url = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/ai/v1/chat/completions"
    assert free.chat_url(cloudflare, ACCOUNT) == url
    for bad in ["", "../x", "0123", ACCOUNT.upper(), ACCOUNT + "/..", ACCOUNT[:-1] + "g"]:
        with pytest.raises(ValueError):
            free.chat_url(cloudflare, bad)
    assert free.chat_url(groq, "") == groq.url


def test_the_cloudflare_model_is_asked_at_the_account_address(monkeypatch):
    gateway, _ = gateway_with(monkeypatch, cloudflare_api_key="c", cloudflare_account_id=ACCOUNT)
    adapter = gateway._make_adapter(CLOUDFLARE, gateway.cred_mgr.load_credentials())
    assert isinstance(adapter, OpenAIAdapter)
    assert adapter.api_url.endswith(f"/accounts/{ACCOUNT}/ai/v1/chat/completions")
    assert adapter.api_key == "c" and adapter.model_name == "@cf/openai/gpt-oss-120b"


def test_the_account_id_is_kept_beside_the_key(tmp_path):
    from anka.cli.credentials import CredentialManager

    manager = CredentialManager(config_dir=tmp_path)
    manager.set_key("cloudflare", "c")
    assert not manager.load_credentials().is_provider_configured("cloudflare")
    manager.set_account_id(ACCOUNT)
    creds = manager.load_credentials()
    assert creds.cloudflare_account_id == ACCOUNT and creds.is_provider_configured("cloudflare")
    assert "accounts" not in (tmp_path / "credentials.json").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "answers, stored",
    [(["nope", ACCOUNT, "n"], ACCOUNT), (["nope", "nope", "nope", ACCOUNT], None)],
)
def test_login_asks_for_the_account_id_until_it_is_right(answers, stored):
    from typer.testing import CliRunner

    from anka.cli.credentials import CredentialManager
    from anka.cli.main import app

    result = CliRunner().invoke(
        app, ["login", "--provider", "cloudflare", "--key", "c"], input="\n".join(answers) + "\n"
    )
    assert "32 letters and digits" in result.output
    assert CredentialManager().load_credentials().cloudflare_account_id == stored
    if stored is None:
        assert "Nothing was saved" in result.output


def test_a_header_reset_far_away_is_not_believed():
    now = utc(2026, 12, 26, 12)
    openrouter = free.SOURCES[0]
    assert free.rest_until(openrouter, now, now + 25 * 3_600) == now + 25 * 3_600
    assert free.rest_until(openrouter, now, now + 27 * 3_600) == utc(2026, 12, 27)


async def test_two_processes_keep_the_later_rest(monkeypatch):
    keys = dict(openrouter_api_key="o", gemini_api_key="g")
    first_process, _seen, _events = scripted_gateway(monkeypatch, {}, **keys)
    second_process, _seen, _events = scripted_gateway(monkeypatch, {}, **keys)
    first_process._rest_used_up(router.FREE_MODEL, ProviderError(DAILY, status=429))
    second_process._rest_used_up(
        "free/gemini/gemini-3.8-flash", ProviderError(DAILY, status=429, reset_at=None)
    )
    rests = free.load_rests(free.rests_path())
    assert set(rests) == {"openrouter", "free/gemini/gemini-3.8-flash"}
    assert rests["openrouter"] > time.time()
    assert second_process._free_rests["openrouter"] == rests["openrouter"]


def test_a_later_rest_on_disk_is_not_made_earlier(tmp_path):
    path = tmp_path / "free_rest.json"
    free.save_rests({"openrouter": 100.0}, path)
    merged = free.save_rests({"openrouter": 50.0, "gemini": 70.0}, path)
    assert merged == {"openrouter": 100.0, "gemini": 70.0}
    assert free.load_rests(path) == merged


class PricedAdapter:
    """Stands for an adapter that guesses a price for a name it does not know."""

    def __init__(self, answered):
        self.answered = answered
        self.effort, self.schema, self.think_refused = "", None, False
        self.on_stream = None

    def complete(self, messages, **_options):
        async def reply():
            return ModelResponse(
                content="ok",
                tokens_input=1_000,
                tokens_output=1_000,
                cost_usd=0.00075,
                model_name=self.answered,
            )

        return reply()

    def capabilities(self):
        return ModelCapabilities(input_cost_per_1m=0.15, output_cost_per_1m=0.6)


async def test_a_free_request_costs_nothing_and_the_ledger_names_the_answer(monkeypatch):
    gateway, _seen, _events = scripted_gateway(monkeypatch, {}, gemini_api_key="g")
    del gateway._invoke_model_adapter  # The real path, with an adapter that prices by name.
    entries = []
    monkeypatch.setattr(router.ledger, "record", entries.append)
    gateway._make_adapter = lambda model, _creds: PricedAdapter(free.api_model(model))
    await gateway.execute_request(free_request())
    await gateway.execute_request(GatewayRequest(prompt="x", model_name="gemini-2.5-flash"))
    free_entry, named_entry = entries
    assert free_entry.cost_usd == 0.0 and free_entry.model == "gemini-3.8-flash"
    assert named_entry.cost_usd == pytest.approx(0.00075)


def test_a_source_the_user_agreed_to_makes_free_the_default(monkeypatch):
    creds = Credentials(gemini_api_key="g")
    assert router.resolve_default_model(creds) == "gemini-2.5-flash"
    free.save_agreed(["gemini"], free.agreed_path())
    assert router.resolve_default_model(creds) == router.FREE_MODEL
    assert router.resolve_default_model(Credentials(anthropic_api_key="a")) == "claude-sonnet-5-6"


def random_errors():
    return [
        ProviderError(DAILY, status=429, reset_at=None),
        ProviderError(MINUTE, status=429, retry_after=0.0),
        ProviderError(MINUTE, status=429, retry_after=600.0),
        ProviderError("model not found", status=404, retryable=False),
        ProviderError("gemini-3.8-flash is not supported", status=400, retryable=False),
        ProviderError("payload too large", status=413, retryable=False),
        ProviderError("server error", status=500),
        ProviderError("Insufficient credits", status=402, retryable=False),
        ProviderError("bad request", status=400, retryable=False),
        router.NoOutputError("no output for 20s"),
    ]


@pytest.mark.parametrize("seed", range(12))
async def test_no_request_ever_reaches_a_model_outside_the_table(monkeypatch, seed):
    # Every paid key is set and every source is agreed; the errors come in any order.
    monkeypatch.setattr(router, "list_local_models", lambda _host: [])
    free.save_agreed([source.provider for source in free.SOURCES], free.agreed_path())
    gateway = AIGateway(credential_manager=StaticCredentialManager(Credentials(**ALL_KEYS)))
    rng = random.Random(seed)
    pool = random_errors()
    table = set(free.model_providers())
    seen = []

    async def invoke(request, _credentials):
        seen.append(request.model_name)
        if rng.random() < 0.7:
            raise rng.choice(pool)
        return GatewayResponse(text="ok", model_name=request.model_name)

    gateway._invoke_model_adapter = invoke
    used = set()
    for _ in range(40):
        seen.clear()
        request = free_request(allow_fallbacks=rng.random() < 0.5, max_attempts=2)
        try:
            await gateway.execute_request(request, backoff_base_s=0.0)
        except RuntimeError:
            pass  # Refusals and waits are said in words; they are no answer from a paid model.
        assert set(seen) <= table, seen
        used.update(seen)
        for name in seen:
            assert gateway.resolve_provider_for_model(name) in {s.provider for s in free.SOURCES}
        # The next request starts from a clean state, as a new session would.
        gateway._slow_until.clear()
        free.rests_path().unlink(missing_ok=True)
    # The run really moved along the chain, not only asked its first model.
    assert len(used) >= 4, used
