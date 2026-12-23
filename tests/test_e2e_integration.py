"""End-to-end test for the repository-aware task path."""

from io import StringIO

import pytest
from rich.console import Console

from anka.execution.autonomous import AutonomousExecutor
from anka.gateway import GatewayResponse


class StubGateway:
    def __init__(self, *responses: str) -> None:
        self.responses = list(responses)

    async def execute_request(self, request):
        return GatewayResponse(
            text=self.responses.pop(0),
            model_name=request.model_name,
        )


def task_gateway() -> StubGateway:
    return StubGateway(
        """
        {
          "project_name": ".",
          "project_type": "CLI Tool",
          "frontend_stack": "None",
          "backend_stack": "Python",
          "database_stack": "None",
          "realtime_stack": "None",
          "change_mode": "modify"
        }
        """,
        '[{"path": "hello.py", "description": "Application entry point"}]',
        "print('Hello from Anka')\n",
    )


@pytest.mark.asyncio
async def test_task_generates_and_applies_a_valid_file(tmp_path):
    stream = StringIO()
    console = Console(file=stream, color_system=None, force_terminal=False)
    executor = AutonomousExecutor(
        root_path=tmp_path,
        console=console,
        gateway=task_gateway(),
    )

    succeeded = await executor.execute_autonomous_task(
        "Create a Python hello world file",
        approval_mode="Autonomous",
        max_budget_usd=1.0,
    )

    assert succeeded is True
    assert (tmp_path / "hello.py").read_text(encoding="utf-8") == "print('Hello from Anka')\n"
    assert "Created hello.py" in stream.getvalue()
    assert "python3 hello.py" in stream.getvalue()


@pytest.mark.asyncio
async def test_safe_task_awaits_async_approval_and_applies_file(tmp_path):
    prompts = []

    async def approve(prompt):
        prompts.append(prompt)
        return "y"

    stream = StringIO()
    console = Console(file=stream, color_system=None, force_terminal=False)
    executor = AutonomousExecutor(
        root_path=tmp_path,
        console=console,
        gateway=task_gateway(),
        input_reader=approve,
    )

    succeeded = await executor.execute_autonomous_task(
        "Create a Python hello world file",
        approval_mode="Safe",
        max_budget_usd=1.0,
    )

    assert succeeded is True
    assert prompts == ["Choose [y/N/e]: "]
    assert (tmp_path / "hello.py").read_text(encoding="utf-8") == "print('Hello from Anka')\n"
