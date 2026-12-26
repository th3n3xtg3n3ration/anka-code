# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Run the examples check on the solutions of a bench run, with a real model.

    python tools/try_examples.py RESULTS.json --model MODEL [--task NAME]

RESULTS.json is the output of ``anka bench --json``. Each solution is rebuilt from the task's
files and the diff of its result; the examples check runs on the rebuilt change alone, and the
task's own judge says whether the solution is solved. For each task it prints the verdict, how
many examples passed on the new code, and which examples failed twice. Nothing is written
outside temporary folders.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from anka.agent import examples  # noqa: E402
from anka.bench import judge  # noqa: E402
from anka.bench_task import BenchTask  # noqa: E402
from anka.bench_tasks import ALL_TASKS  # noqa: E402
from anka.execution.changes import FileChange  # noqa: E402
from anka.execution.validation import WorkspaceValidator  # noqa: E402

Ask = Callable[[str, str], Awaitable[str]]


@dataclass
class Row:
    task: str
    solved: bool
    reason: str = ""
    kept: int = 0
    failing: List[str] = field(default_factory=list)
    note: str = ""

    def line(self) -> str:
        verdict = "solved" if self.solved else f"not solved ({self.reason})"
        shown = "; ".join(self.failing) or "none"
        note = f" [{self.note}]" if self.note else ""
        return f"{self.task}: {verdict}; examples passed {self.kept}; failing: {shown}{note}"


def rebuild(task: BenchTask, diff: str, root: Path) -> List[FileChange]:
    """The change of a result: its diff applied to the task's own files, in a scratch folder."""
    for name, text in task.files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    if diff.strip():
        applied = subprocess.run(
            ["git", "apply", "--whitespace=nowarn", "-"],
            cwd=root,
            input=diff.encode("utf-8"),
            capture_output=True,
            check=False,
        )
        if applied.returncode != 0:
            raise ValueError(applied.stderr.decode("utf-8", errors="replace").strip())
    changes = []
    for name, before in task.files.items():
        path = root / name
        after = path.read_bytes() if path.is_file() else None
        if after != before.encode("utf-8"):
            changes.append(FileChange(name, before.encode("utf-8"), after))
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_file() and ".git" not in path.parts and relative not in task.files:
            changes.append(FileChange(relative, None, path.read_bytes()))
    return changes


async def check_one(task: BenchTask, diff: str, ask: Ask) -> Row:
    with tempfile.TemporaryDirectory(prefix="anka-try-examples-") as scratch:
        base = Path(scratch).resolve()
        old, new = base / "old", base / "new"
        old.mkdir()
        new.mkdir()
        try:
            changes = rebuild(task, diff, new)
        except ValueError as exc:
            return Row(task.name, False, f"the diff does not apply: {exc}")
        for name, text in task.files.items():
            (old / name).parent.mkdir(parents=True, exist_ok=True)
            (old / name).write_text(text, encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=old, check=True)
        verdict = await judge(task, new)
        row = Row(task.name, not verdict, verdict)
        if not examples.applies(task.request, changes):
            row.note = "the examples do not apply to this change"
            return row
        found = await examples.check(
            WorkspaceValidator(old, timeout_seconds=60), changes, task.request, ask
        )
        row.kept = found.tried
        row.failing = [item.quote for item in found.failing]
        return row


async def run(
    results: Dict[str, object],
    ask: Ask,
    only: Sequence[str] = (),
    tasks: Sequence[BenchTask] = ALL_TASKS,
) -> List[Row]:
    """Check the solution of each result of a bench run that names a known task."""
    by_name = {task.name: task for task in tasks}
    rows: List[Row] = []
    for item in results.get("results", []):
        name = item.get("task")
        if name not in by_name or (only and name not in only):
            continue
        rows.append(await check_one(by_name[name], item.get("diff", ""), ask))
    return rows


def model_ask(model: str) -> Ask:
    from anka.cli.credentials import CredentialManager
    from anka.cli.specs import make_ask
    from anka.gateway import AIGateway

    gateway = AIGateway(credential_manager=CredentialManager())
    real = make_ask(gateway, model)

    async def ask(system: str, text: str) -> str:
        return (await real(system, text))[0]

    return ask


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("results", type=Path, help="the JSON of `anka bench --json`")
    parser.add_argument("--model", required=True, help="the model that writes the examples")
    parser.add_argument("--task", action="append", default=[], help="only this task")
    args = parser.parse_args(argv)
    results = json.loads(args.results.read_text(encoding="utf-8"))
    rows = asyncio.run(run(results, model_ask(args.model), args.task))
    for row in rows:
        print(row.line())
    return 0


if __name__ == "__main__":
    sys.exit(main())
