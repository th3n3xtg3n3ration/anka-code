"""
Anka AIOS REST API Endpoint Server & FastAPI ASGI Application
"""

import asyncio
from pathlib import Path
from typing import Any, Dict, Optional, Set, Type

from pydantic import BaseModel, Field

try:
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import PlainTextResponse

    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False

from anka import __version__
from anka.cli.config import ConfigManager
from anka.execution.autonomous import AutonomousExecutor
from anka.kernel import ProcessManager, ProcessState
from anka.observability import PrometheusMetricsCollector


class TaskSubmitRequest(BaseModel):
    task_description: str = Field(
        ..., description="Description or goal of the software engineering task"
    )
    budget_usd: float = Field(default=5.0, ge=0.1, description="Maximum budget allocation in USD")
    auto_apply: bool = Field(
        default=False,
        description="Apply generated changes without interactive approval",
    )


class AnkaAPIServer:
    """Core REST API Server logic for Anka AIOS."""

    def __init__(
        self,
        root_path: Optional[Path] = None,
        executor_class: Type[AutonomousExecutor] = AutonomousExecutor,
    ) -> None:
        self.process_mgr = ProcessManager()
        self.metrics_collector = PrometheusMetricsCollector()
        self.root_path = (root_path or Path.cwd()).resolve()
        self.config = ConfigManager(workspace_path=self.root_path).load_config()
        self.executor_class = executor_class
        self._background_tasks: Set[asyncio.Task[Any]] = set()

    async def submit_task(
        self,
        task_description: str,
        budget_usd: float = 5.0,
        auto_apply: bool = False,
    ) -> Dict[str, Any]:
        self.metrics_collector.record_task_submitted()
        proc = await self.process_mgr.create_process(
            "planner",
            ppid=0,
            metadata={
                "task_description": task_description,
                "budget_usd": budget_usd,
                "auto_apply": auto_apply,
            },
        )
        await self.process_mgr.transition_state(proc.pid, ProcessState.INITIALIZING)
        await self.process_mgr.transition_state(proc.pid, ProcessState.READY)
        task = asyncio.create_task(
            self._run_task(proc.pid, task_description, auto_apply, budget_usd),
            name=f"anka-task-{proc.pid}",
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return {
            "status": "accepted",
            "task_id": f"task-{proc.pid}",
            "pid": proc.pid,
            "budget_usd": budget_usd,
            "auto_apply": auto_apply,
            "message": f"Task '{task_description}' accepted by the Anka AIOS kernel.",
        }

    async def _run_task(
        self,
        pid: int,
        task_description: str,
        auto_apply: bool,
        budget_usd: float,
    ) -> None:
        proc = self.process_mgr.get_process(pid)
        if proc is None:
            return
        try:
            await self.process_mgr.transition_state(pid, ProcessState.RUNNING)
            executor = self.executor_class(root_path=self.root_path)
            succeeded = await executor.execute_autonomous_task(
                task_description,
                approval_mode="Autonomous" if auto_apply else "PlanOnly",
                max_budget_usd=budget_usd,
            )
            proc.metadata["result"] = "completed" if succeeded else "failed"
            if succeeded:
                self.metrics_collector.record_task_completed(
                    tokens=0,
                    cost_usd=0.0,
                    model_name=self.config.models.default_model,
                )
            else:
                self.metrics_collector.record_task_failed()
        except asyncio.CancelledError:
            proc.metadata["result"] = "cancelled"
            raise
        except Exception as exc:
            proc.metadata["result"] = "failed"
            proc.metadata["error"] = str(exc)
            self.metrics_collector.record_task_failed()
        finally:
            if not proc.is_terminal():
                await self.process_mgr.transition_state(pid, ProcessState.TERMINATED)

    def get_task_status(self, pid: int) -> Dict[str, Any]:
        proc = self.process_mgr.get_process(pid)
        if proc is None:
            raise KeyError(pid)
        return {
            "task_id": f"task-{pid}",
            "pid": pid,
            "state": proc.state.name,
            "result": proc.metadata.get("result"),
            "error": proc.metadata.get("error"),
        }

    def get_status(self) -> Dict[str, Any]:
        return {
            "active_processes": len(self.process_mgr.list_processes(active_only=True)),
            "total_processes": len(self.process_mgr.list_processes(active_only=False)),
            "default_model": self.config.models.default_model,
            "status": "ACTIVE",
        }

    def get_metrics_prometheus(self) -> str:
        return self.metrics_collector.export_prometheus_text()


# Global API Server Instance
server_instance = AnkaAPIServer()

# FastAPI ASGI Application
if HAS_FASTAPI:
    app = FastAPI(
        title="Anka AIOS REST API",
        description="Autonomous Software Engineering Operating System REST Endpoint",
        version=__version__,
    )

    @app.get("/")
    async def root() -> Dict[str, str]:
        return {"service": "Anka AIOS", "version": __version__, "status": "running"}

    @app.get("/v1/status")
    async def status() -> Dict[str, Any]:
        return server_instance.get_status()

    @app.post("/v1/tasks/submit")
    async def submit_task(body: TaskSubmitRequest) -> Dict[str, Any]:
        return await server_instance.submit_task(
            body.task_description,
            body.budget_usd,
            body.auto_apply,
        )

    @app.get("/v1/tasks/{pid}")
    async def task_status(pid: int) -> Dict[str, Any]:
        try:
            return server_instance.get_task_status(pid)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Task not found") from exc

    @app.get("/v1/metrics", response_class=PlainTextResponse)
    async def metrics() -> str:
        return server_instance.get_metrics_prometheus()

else:
    # Fallback minimal ASGI application if FastAPI is not installed
    async def app(scope: Dict[str, Any], _receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            response_body = (
                b'{"service": "Anka AIOS", "message": "FastAPI required for full routing"}'
            )
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            await send(
                {
                    "type": "http.response.body",
                    "body": response_body,
                }
            )
