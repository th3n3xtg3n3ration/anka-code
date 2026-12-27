# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Rules that name the models anybody may use, and that forbid unattended runs.

Who could abuse it: a request, a fallback or the free chain that reaches a model the company did
not allow; a queued task that starts while a rule forbids unattended runs. The gateway is the one
place every request passes, so the check is there, and no network is used here.
"""

from types import SimpleNamespace

import pytest

from anka.company import rules
from anka.company.rules import Layer, ModelRefused, Reading, Rules
from anka.gateway.base import GatewayRequest
from anka.gateway.router import AIGateway


def _reading(*layers):
    return Reading(list(layers), [], [])


def test_a_model_outside_the_listed_ones_is_not_allowed(monkeypatch):
    monkeypatch.setattr(
        rules,
        "reading_for_run",
        lambda *a, **k: _reading(Layer("company", Rules(models=["claude-sonnet-5-6"]))),
    )
    assert rules.model_allowed("claude-sonnet-5-6")
    assert not rules.model_allowed("some-other-model")


def test_every_layer_that_names_models_must_allow_the_model(monkeypatch):
    monkeypatch.setattr(
        rules,
        "reading_for_run",
        lambda *a, **k: _reading(
            Layer("company", Rules(models=["a", "b"])), Layer("computer", Rules(models=["b", "c"]))
        ),
    )
    assert rules.allowed_models() == ["b"]
    assert rules.model_allowed("b") and not rules.model_allowed("a")


def test_without_a_list_every_model_is_allowed(monkeypatch):
    monkeypatch.setattr(
        rules, "reading_for_run", lambda *a, **k: _reading(Layer("company", Rules()))
    )
    assert rules.allowed_models() is None
    assert rules.model_allowed("anything")


class _Creds:
    def load_credentials(self):
        return SimpleNamespace()


@pytest.mark.asyncio
async def test_the_gateway_refuses_an_unlisted_model_before_sending_anything(monkeypatch):
    monkeypatch.setattr(
        rules,
        "reading_for_run",
        lambda *a, **k: _reading(Layer("company", Rules(models=["listed-model"]))),
    )
    gateway = AIGateway(credential_manager=_Creds())
    sent = []

    async def never(*args, **kwargs):
        sent.append(args)
        raise AssertionError("a request was sent")

    monkeypatch.setattr(gateway, "_invoke_model_adapter", never)
    request = GatewayRequest(prompt="hi", model_name="unlisted-model")
    with pytest.raises(ModelRefused, match="unlisted-model"):
        await gateway.execute_request(request)
    assert sent == []


def test_unattended_runs_are_allowed_unless_a_layer_forbids_them(monkeypatch):
    monkeypatch.setattr(
        rules, "reading_for_run", lambda *a, **k: _reading(Layer("company", Rules()))
    )
    assert rules.unattended_allowed()
    monkeypatch.setattr(
        rules,
        "reading_for_run",
        lambda *a, **k: _reading(Layer("company", Rules(unattended=False))),
    )
    assert not rules.unattended_allowed()


def test_a_queue_worker_takes_no_task_while_unattended_runs_are_forbidden(monkeypatch):
    from anka.execution.worker import TaskWorker

    monkeypatch.setattr(
        rules,
        "reading_for_run",
        lambda *a, **k: _reading(Layer("company", Rules(unattended=False))),
    )

    class Store:
        def claim_next(self, *args):
            raise AssertionError("a queued task was claimed")

        def queue_due(self, *args):
            raise AssertionError("queue checked")

    worker = TaskWorker.__new__(TaskWorker)
    worker.store = Store()
    worker.workspace = None
    worker.owner = "test"

    import asyncio

    asyncio.run(worker._work_through(False, 0.0))  # Returns at once, claims nothing.
