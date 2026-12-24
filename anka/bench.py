"""Measure how well a model works with Anka, on small tasks with hidden checks."""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass
from io import StringIO
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from anka.agent.hooks import Hooks
from anka.bench_task import BenchTask
from anka.bench_tasks import TASKS
from anka.cli.ui.style import make_console
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.changes import FileChange
from anka.execution.validation import ValidationStatus, WorkspaceValidator

HIDDEN_SECONDS = 60.0
# Only a name for the build cache; nothing is written there.
BENCH_CACHE = Path("/anka-bench")


@dataclass
class BenchResult:
    task: str
    model: str
    solved: bool
    # Why not, in a few words.
    reason: str
    seconds: float
    requests: int
    tokens: int
    cost_usd: float
    repairs: int
    # What the model did, as a patch.
    diff: str = ""


async def run_task(
    task: BenchTask,
    model: Optional[str],
    *,
    budget_usd: float,
    timeout_seconds: float,
    second_look: bool = False,
    gateway: Any = None,
) -> BenchResult:
    """Let Anka do one task in a folder of its own, then look at the result."""
    with tempfile.TemporaryDirectory(prefix="anka-bench-") as directory:
        root = Path(directory).resolve() / task.name
        root.mkdir()
        for name, text in task.files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text, encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        executor = AutonomousExecutor(
            root_path=root,
            console=make_console(StringIO()),
            gateway=gateway,
            model_name=model,
            live=False,
        )
        # Personal settings would make results of two people differ.
        executor.hooks = Hooks()
        executor.project = BENCH_CACHE / task.name  # Compilers start warm.
        executor.allow_test_changes = True  # The hidden tests decide.
        executor.attempts, executor.max_repairs = 1, 2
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
            model=model or ", ".join(usage.models),
            solved=not reason,
            reason=reason,
            seconds=round(seconds, 1),
            requests=usage.requests,
            tokens=usage.total_tokens,
            cost_usd=round(usage.cost_usd, 6),
            repairs=outcome.repairs,
            diff=outcome.diff,
        )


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
    on_result: Callable[[BenchResult], None] = lambda _result: None,
    gateway: Any = None,
) -> List[BenchResult]:
    """Run every task with every model; results come in the order of the work."""
    free = asyncio.Semaphore(parallel)

    async def one(model: Optional[str], task: BenchTask) -> BenchResult:
        async with free:
            result = await run_task(
                task,
                model,
                budget_usd=budget_usd,
                timeout_seconds=timeout_seconds,
                second_look=second_look,
                gateway=gateway,
            )
        on_result(result)
        return result

    work = [
        asyncio.ensure_future(one(model, task))
        for model in models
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
                "tokens": sum(result.tokens for result in mine),
                "cost_usd": round(sum(result.cost_usd for result in mine), 6),
            }
        )
    return sorted(lines, key=lambda line: (-line["solved"] / line["tasks"], line["cost_usd"]))


def as_dict(results: Sequence[BenchResult]) -> Dict[str, Any]:
    return {"summary": summary(results), "results": [asdict(result) for result in results]}
