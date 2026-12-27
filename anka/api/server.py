# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka REST API Endpoint Server & FastAPI ASGI Application
"""

import asyncio
import hmac
import json
import os
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Type

from pydantic import BaseModel, Field

try:
    from fastapi import Depends, FastAPI, Header, HTTPException, Request
    from fastapi.responses import PlainTextResponse, StreamingResponse

    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False

from anka import __version__
from anka.api import pairing
from anka.conversation.session import SessionManager
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.worker import TaskWorker
from anka.gateway import AIGateway
from anka.kernel.store import CANCELLED, FAILED, QUEUED, RUNNING, SUCCEEDED, TaskRecord, TaskStore
from anka.observability import PrometheusMetricsCollector

MAX_PENDING_TASKS = 20
# Far more than the longest task; without a limit, anyone could fill the memory.
MAX_BODY_BYTES = 1_000_000
# A stream holds a connection and a poll loop; more than this at once is refused.
MAX_STREAMS = 8
STREAM_SECONDS = 3600.0
STREAM_POLL_SECONDS = 1.0
FINAL_STATES = (SUCCEEDED, FAILED, CANCELLED)
MAX_CONVERSATIONS = 100
MAX_TURNS = 50
MAX_TURN_CHARS = 20_000


class AutoApplyDisabledError(RuntimeError):
    """Raised when a remote caller asks for unattended writes without operator opt-in."""


class QueueFullError(RuntimeError):
    """Raised when accepting another task would exceed the pending limit."""


class TaskSubmitRequest(BaseModel):
    task_description: str = Field(
        ...,
        min_length=1,
        max_length=20_000,
        description="Description or goal of the software engineering task",
    )
    budget_usd: float = Field(
        default=5.0, ge=0.1, le=100.0, description="Maximum budget allocation in USD"
    )
    auto_apply: bool = Field(
        default=False,
        description="Apply generated changes without interactive approval",
    )
    idempotency_key: Optional[str] = Field(default=None, min_length=1, max_length=200)


class AnkaAPIServer:
    """Core REST API Server logic for Anka."""

    def __init__(
        self,
        root_path: Optional[Path] = None,
        executor_class: Type[Any] = AutonomousExecutor,
        store: Optional[TaskStore] = None,
    ) -> None:
        self.metrics_collector = PrometheusMetricsCollector()
        self.root_path = (root_path or Path.cwd()).resolve()
        self.executor_class = executor_class
        self._store = store
        self._drain: Optional[asyncio.Task[None]] = None
        self._streams = 0

    @property
    def store(self) -> TaskStore:
        """Open the store on first use, so importing this module writes nothing."""
        if self._store is None:
            self._store = TaskStore()
        return self._store

    async def submit_task(
        self,
        task_description: str,
        budget_usd: float = 5.0,
        auto_apply: bool = False,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        if auto_apply and os.environ.get("ANKA_API_ALLOW_AUTO_APPLY") != "1":
            raise AutoApplyDisabledError(
                "auto_apply is disabled; the operator must set ANKA_API_ALLOW_AUTO_APPLY=1"
            )
        counts = self.store.counts(self.root_path)
        if counts.get(QUEUED, 0) + counts.get(RUNNING, 0) >= MAX_PENDING_TASKS:
            raise QueueFullError(f"At most {MAX_PENDING_TASKS} tasks may be pending")
        task = self.store.submit(
            self.root_path,
            task_description,
            budget_usd,
            approval_mode="Autonomous" if auto_apply else "PlanOnly",
            idempotency_key=idempotency_key,
        )
        self.metrics_collector.record_task_submitted()
        self.start_worker()
        return {
            "status": "accepted",
            "task_id": task.id,
            "budget_usd": task.budget_usd,
            "auto_apply": task.approval_mode == "Autonomous",
        }

    def start_worker(self) -> None:
        """Drain the queue in the background unless that is already happening."""
        if self._drain is None or self._drain.done():
            worker = TaskWorker(
                self.store,
                self.root_path,
                executor_factory=self._make_executor,
                on_finished=self._record_metrics,
            )
            # Watching also picks up tasks left behind by a crashed process.
            self._drain = asyncio.create_task(worker.run(watch=True), name="anka-worker")

    def _make_executor(self) -> Any:
        executor = self.executor_class(root_path=self.root_path)
        executor.require_tests = True  # Nobody looks at the change, as with "anka work".
        return executor

    async def shutdown(self) -> None:
        """Stop the worker, returning any running task to the queue."""
        if self._drain is not None:
            self._drain.cancel()
            await asyncio.gather(self._drain, return_exceptions=True)
            self._drain = None

    def _record_metrics(self, task: TaskRecord) -> None:
        self.metrics_collector.record_usage(
            tokens=int(task.result.get("tokens", 0)),
            cost_usd=float(task.result.get("cost_usd", 0.0)),
            models=task.result.get("models", {}),
        )
        if task.status == SUCCEEDED:
            self.metrics_collector.record_task_completed()
        else:
            self.metrics_collector.record_task_failed()

    def _get(self, task_id: str) -> TaskRecord:
        task = self.store.get(task_id)
        if task.workspace != str(self.root_path):
            raise KeyError(task_id)
        return task

    def get_task_status(self, task_id: str) -> Dict[str, Any]:
        task = self._get(task_id)
        return {
            "task_id": task.id,
            "state": task.status,
            "attempts": task.attempts,
            "created_at": task.created_at,
            "started_at": task.started_at,
            "finished_at": task.finished_at,
            "error": task.error,
            "result": task.result,
        }

    def cancel_task(self, task_id: str) -> Dict[str, Any]:
        self._get(task_id)
        self.store.cancel(task_id)
        return self.get_task_status(task_id)

    def stream_task(self, task_id: str) -> AsyncIterator[Dict[str, Any]]:
        """Yield the task each time its state changes, until it is finished or the stream is old.

        The limit is checked here, when the stream is asked for, so a refused stream gets an error.
        """
        if self._streams >= MAX_STREAMS:
            raise QueueFullError(f"At most {MAX_STREAMS} streams may be open")
        self._streams += 1
        return self._follow(task_id)

    async def _follow(self, task_id: str) -> AsyncIterator[Dict[str, Any]]:
        try:
            last, waited = None, 0.0
            while True:
                status = self.get_task_status(task_id)
                if status["state"] != last:
                    last = status["state"]
                    yield status
                if last in FINAL_STATES or waited >= STREAM_SECONDS:
                    return
                await asyncio.sleep(STREAM_POLL_SECONDS)
                waited += STREAM_POLL_SECONDS
        finally:
            self._streams -= 1

    def list_conversations(self, limit: int = 50) -> List[Dict[str, Any]]:
        """The conversations of this project, newest first; only their titles and sizes."""
        found, _ = SessionManager().summaries(
            workspace=str(self.root_path),
            limit=max(1, min(limit, MAX_CONVERSATIONS)),
            strict=True,
        )
        return [
            {
                "session_id": item.session_id,
                "title": item.title,
                "turns": item.turns,
                "updated": item.updated,
            }
            for item in found
        ]

    def get_conversation(self, session_id: str) -> Dict[str, Any]:
        """One conversation of this project: its requests and answers, the last turns only."""
        try:
            summary = SessionManager().info(session_id)
            session = SessionManager().resume(session_id)
        except (KeyError, RuntimeError, ValueError) as exc:
            raise KeyError(session_id) from exc
        if summary is None or summary.workspace != str(self.root_path):
            raise KeyError(session_id)
        turns = session.turns[-MAX_TURNS:]
        return {
            "session_id": session.session_id,
            "title": summary.title,
            "turns": [
                {
                    "request": turn.user_prompt[:MAX_TURN_CHARS],
                    "answer": turn.assistant_response[:MAX_TURN_CHARS],
                    "model": turn.model_name,
                }
                for turn in turns
            ],
            "total_turns": len(session.turns),
        }

    def get_status(self) -> Dict[str, Any]:
        return {
            "tasks": self.store.counts(self.root_path),
            "default_model": AIGateway().default_model(),
            "status": "ACTIVE",
        }

    def get_metrics_prometheus(self) -> str:
        return self.metrics_collector.export_prometheus_text()


async def _as_sse(events: AsyncIterator[Dict[str, Any]]) -> AsyncIterator[bytes]:
    """Server-sent events: one "state" event per change, each as one JSON line."""
    async for item in events:
        data = json.dumps(item, ensure_ascii=False)
        yield f"event: state\ndata: {data}\n\n".encode("utf-8")


class LimitBody:
    """Refuse a large request while it arrives; the token is only checked after its body."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        received, messages = 0, []
        while True:
            message = await receive()
            messages.append(message)
            received += len(message.get("body", b""))
            if received > MAX_BODY_BYTES:
                await send({"type": "http.response.start", "status": 413, "headers": []})
                await send({"type": "http.response.body", "body": b"The request is too large"})
                return
            if not message.get("more_body"):
                break

        async def replay() -> Any:
            return messages.pop(0) if messages else await receive()

        await self.app(scope, replay, send)


# Global API Server Instance
server_instance = AnkaAPIServer()

# FastAPI ASGI Application
if HAS_FASTAPI:

    async def require_token(authorization: str = Header(default="")) -> None:
        """Fail closed: without a configured token, no endpoint is usable."""
        expected = os.environ.get("ANKA_API_TOKEN", "")
        if not expected:
            raise HTTPException(status_code=503, detail="ANKA_API_TOKEN is not configured")
        scheme, _, supplied = authorization.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            supplied.strip().encode("utf-8"), expected.encode("utf-8")
        ):
            raise HTTPException(
                status_code=401,
                detail="Invalid or missing token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    app = FastAPI(
        title="Anka Code REST API",
        description="Autonomous Software Engineering Operating System REST Endpoint",
        version=__version__,
    )
    app.add_middleware(LimitBody)
    app.router.add_event_handler("shutdown", server_instance.shutdown)
    authenticated = [Depends(require_token)]

    @app.get("/")
    async def root() -> Dict[str, str]:
        return {"service": "Anka Code", "version": __version__, "status": "running"}

    @app.get("/v1/status", dependencies=authenticated)
    async def status() -> Dict[str, Any]:
        return server_instance.get_status()

    @app.post("/v1/tasks/submit", dependencies=authenticated)
    async def submit_task(body: TaskSubmitRequest) -> Dict[str, Any]:
        try:
            return await server_instance.submit_task(
                body.task_description,
                body.budget_usd,
                body.auto_apply,
                body.idempotency_key,
            )
        except AutoApplyDisabledError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except QueueFullError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/v1/tasks/{task_id}", dependencies=authenticated)
    async def task_status(task_id: str) -> Dict[str, Any]:
        try:
            return server_instance.get_task_status(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Task not found") from exc

    @app.post("/v1/tasks/{task_id}/cancel", dependencies=authenticated)
    async def cancel_task(task_id: str) -> Dict[str, Any]:
        try:
            return server_instance.cancel_task(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Task not found") from exc

    @app.get("/v1/tasks/{task_id}/events", dependencies=authenticated)
    async def task_events(task_id: str) -> Any:
        try:
            server_instance.get_task_status(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Task not found") from exc
        try:
            events = server_instance.stream_task(task_id)
        except QueueFullError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        return StreamingResponse(_as_sse(events), media_type="text/event-stream")

    @app.get("/v1/conversations", dependencies=authenticated)
    async def conversations(limit: int = 50) -> List[Dict[str, Any]]:
        return server_instance.list_conversations(limit)

    @app.get("/v1/conversations/{session_id}", dependencies=authenticated)
    async def conversation(session_id: str) -> Dict[str, Any]:
        try:
            return server_instance.get_conversation(session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Conversation not found") from exc

    @app.get("/v1/metrics", response_class=PlainTextResponse, dependencies=authenticated)
    async def metrics() -> str:
        return server_instance.get_metrics_prometheus()

    class PairClaim(BaseModel):
        name: str = Field(..., min_length=1, max_length=80)
        code: str = Field(..., min_length=1, max_length=20)

    class PairAnswer(BaseModel):
        verb: str = Field(..., min_length=1, max_length=10)

    def check_caller(request: Request, need_json: bool) -> None:
        """Only this computer may ask, and never a page in a browser; the body is JSON."""
        if not pairing.is_loopback(request.client.host if request.client else ""):
            raise HTTPException(status_code=403, detail="Only this computer may ask")
        refused = pairing.web_refused(request.headers, need_json)
        if refused == "page":
            raise HTTPException(status_code=403, detail="A page in a browser may not ask this")
        if refused == "json":
            raise HTTPException(status_code=415, detail="Send the request as JSON")

    async def require_pair(request: Request, authorization: str = Header(default="")) -> None:
        """A paired program's token, from this computer only. Anything else is refused."""
        check_caller(request, need_json=request.method == "POST")
        scheme, _, supplied = authorization.partition(" ")
        pair = pairing.find(supplied.strip()) if scheme.lower() == "bearer" else None
        if pair is None:
            raise HTTPException(
                status_code=401,
                detail="Invalid or missing token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        request.state.pair = pair

    @app.post("/v1/pairs/claim")
    async def pair_claim(body: PairClaim, request: Request) -> Dict[str, Any]:
        """The one-time code for a program, given once: the token comes back; nothing else is kept."""
        check_caller(request, need_json=True)
        try:
            token = pairing.claim(body.name, body.code)
        except pairing.PairLimited as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except pairing.PairError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {
            "name": pairing.valid_name(body.name),
            "token": token,
            "rights": list(pairing.RIGHTS),
        }

    @app.get("/v1/questions", dependencies=[Depends(require_pair)])
    async def pair_questions(request: Request) -> Dict[str, Any]:
        """The waiting questions this program may see, with their full text and their fingerprint."""
        try:
            items = pairing.questions(server_instance.root_path, request.state.pair)
        except pairing.PairError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {"questions": items}

    @app.post("/v1/questions/{digest}/answer", dependencies=[Depends(require_pair)])
    async def pair_answer(digest: str, body: PairAnswer, request: Request) -> Dict[str, Any]:
        """Allow once, or no, for the question with this fingerprint, if it is one the program may answer."""
        try:
            message = pairing.answer(
                server_instance.root_path, request.state.pair, digest, body.verb
            )
        except pairing.PairError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {"message": message}

else:
    # Fallback minimal ASGI application if FastAPI is not installed
    async def app(scope: Dict[str, Any], _receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            response_body = (
                b'{"service": "Anka Code", "message": "FastAPI required for full routing"}'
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
