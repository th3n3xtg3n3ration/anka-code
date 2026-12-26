# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""API task execution, authentication, and abuse-limit tests."""

import asyncio

import pytest

pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from anka.api import server as api  # noqa: E402
from anka.api.server import AnkaAPIServer  # noqa: E402
from anka.execution.autonomous import TaskOutcome  # noqa: E402
from anka.gateway import TaskUsage  # noqa: E402


class SuccessfulExecutor:
    def __init__(self, root_path):
        self.root_path = root_path
        self.last_outcome = None

    async def execute_autonomous_task(self, task_description, approval_mode, max_budget_usd):
        assert approval_mode == "PlanOnly"
        assert max_budget_usd == 5.0
        usage = TaskUsage(requests=1, prompt_tokens=7, cost_usd=0.25, models={"m": 1})
        self.last_outcome = TaskOutcome(status="planned", usage=usage)
        return True


async def test_submitted_task_runs_and_reports_usage(tmp_path):
    server = AnkaAPIServer(root_path=tmp_path, executor_class=SuccessfulExecutor)
    result = await server.submit_task("Fix the scheduler")
    for _ in range(100):
        status = server.get_task_status(result["task_id"])
        if status["state"] == "succeeded":
            break
        await asyncio.sleep(0.05)
    await server.shutdown()

    assert status["state"] == "succeeded"
    assert status["result"]["tokens"] == 7
    metrics = server.get_metrics_prometheus()
    assert "anka_tokens_used_total 7" in metrics
    assert "anka_cost_usd_total 0.250000" in metrics

    restarted = AnkaAPIServer(root_path=tmp_path, executor_class=SuccessfulExecutor)
    assert restarted.get_task_status(result["task_id"])["state"] == "succeeded"


@pytest.fixture
def client(tmp_path, monkeypatch):
    server = AnkaAPIServer(root_path=tmp_path, executor_class=SuccessfulExecutor)
    monkeypatch.setattr(server, "start_worker", lambda: None)
    monkeypatch.setattr(api, "server_instance", server)
    return TestClient(api.app)


HEADERS = {"Authorization": "Bearer correct-token"}


def test_api_fails_closed_without_valid_token(client, monkeypatch):
    assert client.get("/v1/status", headers=HEADERS).status_code == 503
    monkeypatch.setenv("ANKA_API_TOKEN", "correct-token")
    paths = ["/v1/status", "/v1/metrics", "/v1/tasks/x"]
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "correct-token"}):
        assert [client.get(path, headers=headers).status_code for path in paths] == [401] * 3
        body = {"task_description": "x"}
        assert client.post("/v1/tasks/submit", json=body, headers=headers).status_code == 401
    assert client.get("/v1/status", headers=HEADERS).status_code == 200


def test_api_limits_auto_apply_and_queue_size(client, monkeypatch):
    monkeypatch.setenv("ANKA_API_TOKEN", "correct-token")

    def submit(**body):
        return client.post(
            "/v1/tasks/submit", json={"task_description": "x", **body}, headers=HEADERS
        )

    assert submit(auto_apply=True).status_code == 403
    accepted = [submit() for _ in range(api.MAX_PENDING_TASKS)]
    assert {response.status_code for response in accepted} == {200}
    assert submit().status_code == 429

    task_id = accepted[0].json()["task_id"]
    cancelled = client.post(f"/v1/tasks/{task_id}/cancel", headers=HEADERS)
    assert cancelled.json()["state"] == "cancelled"
    assert submit().status_code == 200
