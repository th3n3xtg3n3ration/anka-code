# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Measure how well a model works with Anka, on small tasks with hidden checks."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from functools import partial
from io import StringIO
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Iterator, List, Optional, Sequence

from anka.agent.hooks import Hooks
from anka.agent.policy import Policy
from anka.bench_task import BenchTask
from anka.bench_tasks import TASKS
from anka.cli.ui.screen import plain
from anka.cli.ui.style import make_console
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.changes import FileChange, as_patch
from anka.execution.isolation import run_command
from anka.execution.process import shell_command, shell_name
from anka.execution.validation import ValidationStatus, WorkspaceValidator
from anka.execution.workspace_copy import IGNORED_DIRECTORIES
from anka.gateway.router import FREE_MODEL

HIDDEN_SECONDS = 60.0
MAX_DIFF_BYTES = 200_000
REQUEST = "{request}"
# Only a name for the build cache; nothing is written there.
BENCH_CACHE = Path("/anka-bench")
# ``anka bench --model free``: the free models in turn; each task names the models that answered.
FREE = "free"


@contextmanager
def _work_folder() -> Iterator[str]:
    """A folder for one task. Windows keeps a stopped agent's folder for a moment: what cannot
    be deleted then is left to the system's temporary folder and is no failure of the task."""
    directory = tempfile.mkdtemp(prefix="anka-bench-")
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)


@dataclass
class BenchResult:
    task: str
    model: str
    solved: bool
    # Why not, in a few words.
    reason: str
    seconds: float
    # Unknown for other agents.
    requests: Optional[int]
    tokens: Optional[int]
    cost_usd: Optional[float]
    repairs: Optional[int]
    # How many tries Anka made; unknown for other agents.
    tries: Optional[int] = None
    # What the model did, as a patch.
    diff: str = ""


async def run_task(
    task: BenchTask,
    model: Optional[str],
    *,
    budget_usd: float,
    timeout_seconds: float,
    second_look: bool = False,
    attempts: int = 1,
    gateway: Any = None,
) -> BenchResult:
    """Let Anka do one task in a folder of its own, then look at the result."""
    with _work_folder() as directory:
        root = Path(directory).resolve() / task.name
        root.mkdir()
        _set_up(task, root)
        executor = AutonomousExecutor(
            root_path=root,
            console=make_console(StringIO()),
            gateway=gateway,
            model_name=FREE_MODEL if model == FREE else model,
            live=False,
        )
        # Another model must not answer for the measured one; the free models are the chain.
        if gateway is None and model != FREE:
            executor.gateway.gateway.fallback_models = []
        # Personal settings would make results of two people differ.
        executor.hooks = Hooks()
        executor.policy = Policy()
        executor.project = BENCH_CACHE / task.name  # Compilers start warm.
        executor.allow_test_changes = True  # The hidden tests decide.
        executor.attempts, executor.max_repairs = attempts, 2
        executor.second_look = second_look
        started = time.monotonic()
        work = executor.execute_autonomous_task(
            task.request, approval_mode="Autonomous", max_budget_usd=budget_usd
        )
        reason = ""
        try:
            await asyncio.wait_for(work, timeout_seconds)
        except asyncio.TimeoutError:
            reason = f"not finished after {timeout_seconds:.0f}s"
        seconds = time.monotonic() - started
        outcome = executor.last_outcome
        assert outcome is not None
        if not reason and outcome.status != "applied":
            reason = (outcome.error or outcome.status).splitlines()[0]
        reason = reason or await judge(task, root)
        usage = outcome.usage
        return BenchResult(
            task=task.name,
            model=_label(model, list(usage.models)),
            solved=not reason,
            reason=reason,
            seconds=round(seconds, 1),
            requests=usage.requests,
            tokens=usage.total_tokens,
            cost_usd=round(usage.cost_usd, 6),
            repairs=outcome.repairs,
            tries=outcome.attempts,
            diff=outcome.diff,
        )


def _label(model: Optional[str], answered: List[str]) -> str:
    """The model of a result: the one asked for, or for the free models the ones that answered."""
    if model == FREE:
        return "free: " + (", ".join(answered) or "no model answered")
    return model or ", ".join(answered)


def _set_up(task: BenchTask, root: Path) -> None:
    for name, text in task.files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)


async def run_other_agent(task: BenchTask, command: str, *, timeout_seconds: float) -> BenchResult:
    """Let another program do the task, and judge its work in the same way.

    ``{request}`` in the command stands for what to do. The program runs as the user
    would start it: with their settings and rights, outside Anka's sandbox.
    """
    with _work_folder() as directory:
        root = Path(directory).resolve() / task.name
        root.mkdir()
        _set_up(task, root)
        before = _contents(root)
        # Through the environment, so that no shell reads the request as code.
        variable = "$env:BENCH_REQUEST" if shell_name() == "PowerShell" else "$BENCH_REQUEST"
        # Quotes of the user around it would undo the ones that are needed.
        quoted = re.compile(rf"([\"']?){re.escape(REQUEST)}\1")
        line = quoted.sub(lambda _match: f'"{variable}"', command)
        env = {**os.environ, "BENCH_REQUEST": task.request}
        cancelled = threading.Event()
        try:
            result = await asyncio.to_thread(
                run_command, shell_command(line), root, env, timeout_seconds, cancelled
            )
        except asyncio.CancelledError:
            cancelled.set()
            raise
        after = _contents(root)
        if result.timed_out:
            reason = f"not finished after {timeout_seconds:.0f}s"
        elif result.returncode:
            said = " ".join(plain(result.output).split())[-300:]
            reason = f"ended with exit code {result.returncode}" + (f": {said}" if said else "")
        else:
            reason = await judge(task, root)
        changes = [
            FileChange(name, before.get(name), after.get(name))
            for name in sorted({*before, *after})
            if before.get(name) != after.get(name)
        ]
        return BenchResult(
            task=task.name,
            model=" ".join(command.replace(REQUEST, "").split()),
            solved=not reason,
            reason=reason,
            seconds=round(result.duration_seconds, 1),
            requests=None,
            tokens=None,
            cost_usd=None,
            repairs=None,
            diff=as_patch(changes),
        )


def _contents(root: Path) -> Dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and path.stat().st_size < MAX_DIFF_BYTES
        and not IGNORED_DIRECTORIES.intersection(path.relative_to(root).parts)
    }


async def judge(task: BenchTask, root: Path) -> str:
    """Return what is wrong with the finished project, or nothing."""
    for name in task.keep:
        path = root / name
        if not path.is_file() or path.read_text(encoding="utf-8") != task.files[name]:
            return f"{name} was changed"
    validator = WorkspaceValidator(root, timeout_seconds=HIDDEN_SECONDS)
    validator.project = BENCH_CACHE / task.name
    report = await validator.validate_async(_files(task.hidden))
    if report.status is ValidationStatus.NOT_RUN:
        return report.reason
    if report.status is ValidationStatus.FAILED:
        return "the hidden tests fail" if task.hidden else "its own tests fail"
    for number, mutant in enumerate(task.mutants, start=1):
        report = await validator.validate_async(_files(mutant))
        if report.status is not ValidationStatus.FAILED:
            return f"its tests miss mistake {number} of {len(task.mutants)}"
    return ""


def _files(texts: Dict[str, str]) -> List[FileChange]:
    return [FileChange(name, None, text.encode("utf-8")) for name, text in texts.items()]


async def run_bench(
    models: Sequence[Optional[str]],
    tasks: Sequence[BenchTask] = TASKS,
    *,
    rounds: int = 1,
    parallel: int = 1,
    budget_usd: float = 0.5,
    timeout_seconds: float = 300.0,
    second_look: bool = False,
    attempts: int = 1,
    on_result: Callable[[BenchResult], None] = lambda _result: None,
    gateway: Any = None,
    agents: Sequence[str] = (),
) -> List[BenchResult]:
    """Run every task with every model and agent; results come in the order of the work."""
    free = asyncio.Semaphore(parallel)

    async def anka(model: Optional[str], task: BenchTask) -> BenchResult:
        return await run_task(
            task,
            model,
            budget_usd=budget_usd,
            timeout_seconds=timeout_seconds,
            second_look=second_look,
            attempts=attempts,
            gateway=gateway,
        )

    async def other(command: str, task: BenchTask) -> BenchResult:
        return await run_other_agent(task, command, timeout_seconds=timeout_seconds)

    async def one(work: Callable[[], Awaitable[BenchResult]]) -> BenchResult:
        async with free:
            result = await work()
        on_result(result)
        return result

    work = [
        asyncio.ensure_future(one(partial(how, who, task)))
        for how, who in [*((anka, model) for model in models), *((other, name) for name in agents)]
        for _ in range(rounds)
        for task in tasks
    ]
    try:
        return list(await asyncio.gather(*work))
    finally:
        for item in work:
            item.cancel()
        await asyncio.gather(*work, return_exceptions=True)


def summary(results: Sequence[BenchResult]) -> List[Dict[str, Any]]:
    """Return one line per model, best first."""
    lines = []
    for model in dict.fromkeys(result.model for result in results):
        mine = [result for result in results if result.model == model]
        solved = sum(result.solved for result in mine)
        lines.append(
            {
                "model": model,
                "solved": solved,
                "tasks": len(mine),
                "seconds": round(sum(result.seconds for result in mine), 1),
                "tries": _total([result.tries for result in mine]),
                "tokens": _total([result.tokens for result in mine]),
                "cost_usd": _total([result.cost_usd for result in mine]),
            }
        )
    return sorted(lines, key=lambda line: (-line["solved"] / line["tasks"], line["cost_usd"] or 0))


def _total(values: Sequence[Optional[float]]) -> Optional[float]:
    known = [value for value in values if value is not None]
    return round(sum(known), 6) if known else None


def as_dict(results: Sequence[BenchResult]) -> Dict[str, Any]:
    return {"summary": summary(results), "results": [asdict(result) for result in results]}
