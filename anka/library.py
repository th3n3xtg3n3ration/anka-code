# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Run Anka from Python: the engine of `anka run`, with its events, answers and a stop.

``Run`` is for plain scripts: it works in a thread and gives events as a blocking iterator.
``AsyncRun`` is for asyncio programs: the same calls as coroutines, in the caller's loop.
Both use the same executor and the same event lines as ``anka run --events``, so what a
script sees is what a pipe would see. A question of the agent waits for ``answer``; a run
that nobody answers waits until it is stopped.
"""

from __future__ import annotations

import asyncio
import io
import json
import threading
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Iterator, List, Optional

from rich.console import Console

from anka.cli.language import t
from anka.cli.machine import EventStream, EventView, known_secrets
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.followup import new_id

MODES = {"safe": "Safe", "autonomous": "Autonomous", "plan": "Plan"}
# A stop is only a request: the engine ends at its next step, which is seen as "stopped".
STOPPED = "stopped"


class _Sink:
    """Takes the event lines the engine writes, and hands each one on as a dict."""

    def __init__(self, push: Any) -> None:
        self._push = push
        self._pending = ""

    def write(self, text: str) -> int:
        self._pending += text
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            if line.strip():
                self._push(json.loads(line))
        return len(text)

    def flush(self) -> None:
        return None


class _Engine:
    """The part both classes share: one executor, its events, its questions and its end."""

    def __init__(
        self, task: str, root: Any, budget: float, approval: str, model: Optional[str]
    ) -> None:
        folder = Path(root).expanduser().resolve()
        if not folder.is_dir():
            raise ValueError(t("The project folder {folder} does not exist", folder=str(folder)))
        mode = MODES.get(str(approval).strip().lower())
        if mode is None:
            raise ValueError(t("Approval mode must be Safe, Autonomous, or Plan"))
        if not task or not str(task).strip():
            raise ValueError(t("The task is empty"))
        if budget <= 0:
            raise ValueError(t("Budget must be greater than zero"))
        self.task, self.folder, self.budget = str(task), folder, float(budget)
        self.mode, self.model = mode, model
        self.task_id = new_id()
        self.result: Optional[Dict[str, Any]] = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.questions: List[asyncio.Future] = []
        self.task_running: Optional[asyncio.Task] = None
        self.stop_asked = False
        self.executor: Any = None
        self._push_event: Any = None

    def build(self, push: Any) -> None:
        """Make the executor; ``push`` gets each event as a dict."""
        self._push_event = push
        sink = _Sink(push)
        console = Console(file=io.StringIO(), width=100, color_system=None)
        self.executor = AutonomousExecutor(
            root_path=self.folder,
            console=console,
            model_name=self.model,
            input_reader=self.ask,
        )
        self.executor.secrets = known_secrets()
        self.executor.task_id = self.task_id
        self.executor.view = EventView(console, EventStream(sink, self.executor.secrets))

    async def ask(self, prompt: str) -> str:
        """The engine asks a question: it goes out as an event, and waits for answer()."""
        future = self.loop.create_future()  # type: ignore[union-attr]
        self.questions.append(future)
        self._push_event({"type": "question", "text": str(prompt)[:2000]})
        try:
            return await future
        finally:
            if future in self.questions:
                self.questions.remove(future)

    async def main(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._push_event({"type": "start", "task_id": self.task_id, "workspace": str(self.folder)})
        self.task_running = asyncio.current_task()
        if self.stop_asked:
            self.task_running.cancel()
        try:
            succeeded = await self.executor.execute_autonomous_task(
                self.task,
                approval_mode=self.mode,
                max_budget_usd=self.budget,
            )
        except asyncio.CancelledError:
            succeeded = False
        outcome = self.executor.last_outcome
        if outcome is not None:
            self.result = {"status": outcome.status, **outcome.to_dict()}
        else:
            self.result = {"status": STOPPED if self.stop_asked else "failed"}
        self.result["succeeded"] = bool(succeeded)
        self._push_event({"type": "end", **self.result})

    def answer(self, text: str) -> bool:
        """Answer the oldest open question; False if none is waiting."""
        if not self.questions:
            return False
        future = self.questions[0]
        self.loop.call_soon_threadsafe(_resolve, future, str(text))  # type: ignore[union-attr]
        return True

    def cancel(self) -> None:
        self.stop_asked = True
        if self.loop is not None and self.task_running is not None:
            try:
                self.loop.call_soon_threadsafe(self.task_running.cancel)
            except RuntimeError:
                pass  # The run ended in this very moment and closed its loop: nothing is left to stop.


def _resolve(future: asyncio.Future, text: str) -> None:
    if not future.done():
        future.set_result(text)


class Run:
    """A run in a thread. Use it with ``with`` to stop it at the end of the block."""

    def __init__(
        self,
        task: str,
        root: Any = ".",
        *,
        budget: float = 5.0,
        approval: str = "Safe",
        model: Optional[str] = None,
    ) -> None:
        self._engine = _Engine(task, root, budget, approval, model)
        self._queue: Any = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()

    @property
    def task_id(self) -> str:
        return self._engine.task_id

    def start(self) -> "Run":
        import queue

        if self._thread is not None:
            raise RuntimeError(t("The run has started already"))
        self._queue = queue.Queue()
        self._engine.build(self._queue.put)
        self._thread = threading.Thread(target=self._main, name="anka-library-run", daemon=True)
        self._thread.start()
        self._ready.wait()
        return self

    def _main(self) -> None:
        try:
            asyncio.run(self._run_and_finish())
        except Exception as exc:  # Nothing may end the thread without a last event.
            self._queue.put({"type": "end", "status": "failed", "error": str(exc)[:500]})
            self._queue.put(None)

    async def _run_and_finish(self) -> None:
        self._ready.set()
        await self._engine.main()
        self._queue.put(None)

    def events(self) -> Iterator[Dict[str, Any]]:
        """Each event as it comes, until the run has ended."""
        if self._queue is None:
            raise RuntimeError(t("The run has not started"))
        while True:
            item = self._queue.get()
            if item is None:
                return
            yield item

    def answer(self, text: str) -> bool:
        return self._engine.answer(text)

    def stop(self) -> None:
        self._engine.cancel()

    def wait(self, timeout: Optional[float] = None) -> Dict[str, Any]:
        if self._thread is None:
            raise RuntimeError(t("The run has not started"))
        self._thread.join(timeout)
        if self._thread.is_alive():
            raise TimeoutError(t("The run has not ended yet"))
        return self._engine.result or {"status": "failed"}

    def __enter__(self) -> "Run":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        if self._thread is not None and self._thread.is_alive():
            self.stop()
        if self._thread is not None:
            self.wait(timeout=60)


class AsyncRun:
    """A run in the caller's asyncio loop; the same calls as Run, as coroutines."""

    def __init__(
        self,
        task: str,
        root: Any = ".",
        *,
        budget: float = 5.0,
        approval: str = "Safe",
        model: Optional[str] = None,
    ) -> None:
        self._engine = _Engine(task, root, budget, approval, model)
        self._queue: Optional[asyncio.Queue] = None
        self._task: Optional[asyncio.Task] = None

    @property
    def task_id(self) -> str:
        return self._engine.task_id

    async def start(self) -> "AsyncRun":
        if self._task is not None:
            raise RuntimeError(t("The run has started already"))
        self._queue = asyncio.Queue()
        self._engine.build(self._queue.put_nowait)
        self._task = asyncio.ensure_future(self._run())
        await asyncio.sleep(0)  # Let the run reach its first step before the caller goes on.
        return self

    async def _run(self) -> None:
        try:
            await self._engine.main()
        finally:
            self._queue.put_nowait(None)  # type: ignore[union-attr]

    async def events(self) -> AsyncIterator[Dict[str, Any]]:
        if self._queue is None:
            raise RuntimeError(t("The run has not started"))
        while True:
            item = await self._queue.get()
            if item is None:
                return
            yield item

    async def answer(self, text: str) -> bool:
        return self._engine.answer(text)

    async def stop(self) -> None:
        self._engine.cancel()

    async def wait(self, timeout: Optional[float] = None) -> Dict[str, Any]:
        if self._task is None:
            raise RuntimeError(t("The run has not started"))
        await asyncio.wait_for(asyncio.shield(self._task), timeout)
        return self._engine.result or {"status": "failed"}

    async def __aenter__(self) -> "AsyncRun":
        return await self.start()

    async def __aexit__(self, *exc: Any) -> None:
        if self._task is not None and not self._task.done():
            await self.stop()
            await asyncio.wait([self._task], timeout=60)
