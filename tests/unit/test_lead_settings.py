# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The settings of the lead: the names of the worker models, and the limits of its questions."""

from anka.cli.config.manager import AgentsConfig, ModelRolesConfig


def test_several_worker_models_may_be_named_as_a_list_or_as_text():
    assert (
        ModelRolesConfig(subagents=["qwen3:4b", " gemma3:4b "]).subagents == "qwen3:4b, gemma3:4b"
    )
    assert ModelRolesConfig(subagents="qwen3:4b, gemma3:4b").subagents == "qwen3:4b, gemma3:4b"
    assert ModelRolesConfig().subagents == ""


def test_the_lead_limits_have_defaults_and_stay_in_their_range():
    agents = AgentsConfig()
    assert agents.lead_questions == 2 and agents.lead_reworks == 2
    assert AgentsConfig(lead_questions=0, lead_reworks=0).lead_reworks == 0
    try:
        AgentsConfig(lead_reworks=9)
    except ValueError:
        return
    raise AssertionError("a rework count above the range is refused")
