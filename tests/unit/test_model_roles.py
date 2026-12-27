# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Models for particular jobs: which model each request takes, and where the setting comes from."""

import pytest

from anka.agent import Agent, AgentEvents
from anka.cli.config import ConfigManager
from anka.cli.config.manager import ConfigError
from anka.gateway import AIGateway, ledger
from anka.models.adapters import openai
from anka.review_pr import run_review
from anka.workspace import config_root
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import project  # noqa: F401
from tests.unit.test_review_pr import INLINE, reply, repository  # noqa: F401

DELEGATE = call("delegate", task="look at cart.py", mode="read")
ROLES = {"plan": "m-plan", "review": "m-review", "subagents": "m-sub", "summary": "m-sum"}
CHAT = {
    "choices": [{"message": {"content": "Hi"}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 3, "completion_tokens": 9},
}


def settle(text):
    config_root().mkdir(parents=True, exist_ok=True)
    (config_root() / "anka.yaml").write_text(text, encoding="utf-8")


def models_of(gateway):
    return [request.model_name for request in gateway.requests]


# Which request takes which model -----------------------------------------------


async def test_each_job_takes_the_model_set_for_it(tmp_path):
    gateway = ScriptedGateway("Asked.", "Reviewed.", "Done.", roles=ROLES)
    agent = Agent(gateway, tmp_path, AgentEvents())
    await agent.run("plan it", model=MODEL, mode="plan")
    await agent.run("review it", model=MODEL, mode="review")
    await agent.run("fix it", model=MODEL, mode="ask")
    assert models_of(gateway) == ["m-plan", "m-review", MODEL]


async def test_unset_roles_keep_the_current_model(tmp_path):
    gateway = ScriptedGateway("A plan.", "Reviewed.", "A summary.")
    agent = Agent(gateway, tmp_path, AgentEvents())
    await agent.run("plan it", model=MODEL, mode="plan")
    await agent.run("review it", model=MODEL, mode="review")
    await agent.compact(MODEL)
    assert models_of(gateway) == [MODEL, MODEL, MODEL]


async def test_summaries_take_the_summary_model(tmp_path):
    gateway = ScriptedGateway("Done.", "A summary.", roles=ROLES)
    agent = Agent(gateway, tmp_path, AgentEvents())
    await agent.run("Hi", model=MODEL)
    await agent.compact(MODEL)
    assert models_of(gateway) == [MODEL, "m-sum"]


async def test_sub_agents_take_the_subagents_model(project):  # noqa: F811
    gateway = ScriptedGateway(DELEGATE, "The sub-agent's answer.", "Final.", roles=ROLES)
    agent = Agent(gateway, project, AgentEvents())
    report = await agent.run("look", model=MODEL)
    assert report.status == "done"
    # The main agent, its sub-agent, and the main agent again.
    assert models_of(gateway) == [MODEL, "m-sub", MODEL]


async def test_a_model_named_for_the_run_keeps_every_job(project):  # noqa: F811
    gateway = ScriptedGateway(DELEGATE, "The sub-agent's answer.", "Final.", "A summary.")
    gateway.roles = ROLES
    agent = Agent(gateway, project, AgentEvents())
    agent.model_pinned = True
    await agent.run("look", model=MODEL)
    await agent.compact(MODEL)
    assert models_of(gateway) == [MODEL, MODEL, MODEL, MODEL]


def test_a_review_takes_the_review_model(repository):  # noqa: F811
    gateway = ScriptedGateway(reply([INLINE]), "No test.", roles=ROLES)
    run_review(repository, base="main", gateway=gateway)
    assert models_of(gateway) == ["m-review", "m-review"]  # The findings, then a proof for the one.


def test_a_model_named_for_the_review_wins(repository):  # noqa: F811
    gateway = ScriptedGateway(reply([INLINE]), "No test.", roles=ROLES)
    run_review(repository, base="main", model="m-named", gateway=gateway)
    assert models_of(gateway) == ["m-named", "m-named"]  # The findings, then a proof for the one.


async def test_plan_mode_runs_keep_the_pinned_model(tmp_path):
    gateway = ScriptedGateway("A plan.", roles=ROLES)
    agent = Agent(gateway, tmp_path, AgentEvents())
    agent.model_pinned = True
    await agent.run("plan it", model=MODEL, mode="plan")
    assert models_of(gateway) == [MODEL]


# Where the setting comes from ------------------------------------------------


def test_only_the_users_own_file_sets_the_models(tmp_path):
    settle("models:\n  plan: claude-opus-5-6\n")
    (tmp_path / ".anka.yaml").write_text("models:\n  plan: m-project\n", encoding="utf-8")
    assert ConfigManager(workspace_path=tmp_path).load_config().models.plan == "claude-opus-5-6"
    assert AIGateway().configured_roles() == {"plan": "claude-opus-5-6"}


def test_a_project_that_sets_models_leaves_the_user_none(tmp_path):
    (tmp_path / ".anka.yaml").write_text("models:\n  review: m-project\n", encoding="utf-8")
    assert AIGateway().configured_roles() == {}
    assert ConfigManager(workspace_path=tmp_path).load_config().models.review == ""


def test_an_unknown_job_is_named_in_the_settings():
    settle("models:\n  coding: claude-opus-5-6\n")
    with pytest.raises(ConfigError, match="models.coding"):
        ConfigManager().load_config()


# Checked before work starts ----------------------------------------------------


async def test_an_unknown_model_stops_the_work_and_names_the_job(tmp_path, monkeypatch):
    settle("models:\n  plan: no-such-model\n")
    gateway = AIGateway()

    async def never(_request):
        raise AssertionError("a request was sent")

    monkeypatch.setattr(gateway, "execute_request", never)
    with pytest.raises(RuntimeError, match="plan mode") as error:
        await Agent(gateway, tmp_path, AgentEvents()).run("plan it", model="gpt-4o", mode="plan")
    assert "no-such-model" in str(error.value)


async def test_a_missing_key_stops_the_work_and_says_where_to_add_it(tmp_path, monkeypatch):
    settle("models:\n  summary: gpt-4o-mini\n")
    gateway = AIGateway()

    async def never(_request):
        raise AssertionError("a request was sent")

    monkeypatch.setattr(gateway, "execute_request", never)
    with pytest.raises(RuntimeError, match="summary") as error:
        await Agent(gateway, tmp_path, AgentEvents()).run("Hi", model="gpt-4o")
    assert "anka login --provider openai" in str(error.value)


# What it costs -----------------------------------------------------------------


async def test_costs_are_counted_for_the_model_that_answered(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    settle("models:\n  plan: gpt-4o-mini\n")

    async def post(_url, _headers, _payload, *_emit, **_options):
        return CHAT

    monkeypatch.setattr(openai, "post_json", post)
    monkeypatch.setattr(openai, "stream_chat_completion", post)
    report = await Agent(AIGateway(), tmp_path, AgentEvents()).run(
        "plan it", model="gpt-4o", mode="plan"
    )
    assert report.status == "done"
    models = ledger.overview(1).models
    assert "gpt-4o-mini" in models and "gpt-4o" not in models
