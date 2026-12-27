# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The rules of Lagari jobs that the console and the window share: asked, refused, or started alone."""

import asyncio

import pytest

from anka.execution import lagari_jobs as jobs
from anka.execution import lagari_service as service


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(jobs, "company_verdict", lambda: ("allow", ""))


def fake_state(projects, agents):
    resources = [{"kind": "agent", "name": name} for name in agents]

    async def call(name, args):
        assert name == "state"
        return {"projects": projects, "resources": resources}

    return call


def run(coro):
    return asyncio.run(coro)


def test_without_a_chosen_target_the_front_end_is_given_the_choices():
    plan = run(
        service.plan_start(
            fake_state(["shop", "blog"], ["writer", "approver-agent"]), "fiyatları düzelt"
        )
    )
    assert plan == {
        "choose": {"projects": ["shop", "blog"], "agents": ["writer", "approver-agent"]}
    }


def test_a_chosen_target_asks_before_a_job_unless_the_user_let_anka_start_alone():
    jobs.set_choice("shop", "writer")
    plan = run(service.plan_start(fake_state([], []), "fiyatları düzelt"))
    assert plan["project"] == "shop" and plan["agent"] == "writer"
    assert plan["alone"] is False and plan["question"]


def test_within_the_users_own_limits_a_job_starts_without_a_question():
    jobs.set_choice("shop", "writer")
    jobs.set_permission("limits")
    jobs.set_standing("shop", "writer", 1000, 5, 5000)
    plan = run(service.plan_start(fake_state([], []), "fiyatları düzelt"))
    assert plan["alone"] is True and plan["question"] is None


def test_a_company_rule_that_denies_refuses_before_anything_else():
    jobs.set_choice("shop", "writer")
    jobs.company_verdict = lambda: ("deny", "rules")
    with pytest.raises(service.Refused):
        run(service.plan_start(fake_state([], []), "x"))


def test_a_job_needing_a_yes_is_not_started_without_it():
    jobs.set_choice("shop", "writer")
    plan = run(service.plan_start(fake_state([], []), "fiyatları düzelt"))
    with pytest.raises(service.Refused):
        run(service.start(fake_state([], []), None, plan, "fiyatları düzelt", approved=False))


def test_a_stop_needs_a_yes():
    with pytest.raises(service.Refused):
        run(service.stop(fake_state([], []), "1", approved=False))


def test_an_answer_goes_into_the_conversation_only_when_it_exists_and_was_not_given():
    with pytest.raises(service.Refused):
        service.use_here("x")  # Not a number.
    with pytest.raises(service.Refused):
        service.use_here("3")  # No such job.


def test_the_status_has_the_same_fields_for_the_console_and_the_window():
    state = run(service.status(None))
    assert set(state) == {"mode", "answered", "project", "agent", "verdict", "jobs"}
    assert state["jobs"] == [] and state["project"] == ""


def test_a_choice_made_under_limits_gets_the_limits_at_once_as_in_the_console():
    jobs.set_permission("limits")
    service.choose("shop", "writer")
    assert jobs.choice() == ("shop", "writer")
    assert jobs.standing() is not None and jobs.standing()["agent"] == "writer"


def test_a_job_line_reads_as_a_sentence_in_the_window():
    # The window shows the job as a sentence, not as a row of fields.
    record = {"run": 1, "agent": "writer", "project": "shop", "state": "done"}
    assert service._sentence(record) == "Job 1 · writer in shop · done"
