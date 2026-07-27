"""API task execution lifecycle tests."""

import asyncio

import pytest

from anka.api.server import AnkaAPIServer
from anka.kernel import ProcessState


class SuccessfulExecutor:
    def __init__(self, root_path):
        self.root_path = root_path

    async def execute_autonomous_task(
        self,
        task_description,
        approval_mode,
        max_budget_usd,
    ):
        assert task_description == "Fix the scheduler"
        assert approval_mode == "PlanOnly"
        assert max_budget_usd == 5.0
        return True


@pytest.mark.asyncio
async def test_submit_task_runs_background_executor(tmp_path):
    server = AnkaAPIServer(root_path=tmp_path, executor_class=SuccessfulExecutor)
    result = await server.submit_task("Fix the scheduler", auto_apply=False)

    tasks = list(server._background_tasks)
    await asyncio.gather(*tasks)
    status = server.get_task_status(result["pid"])

    assert result["status"] == "accepted"
    assert status["state"] == ProcessState.TERMINATED.name
    assert status["result"] == "completed"
