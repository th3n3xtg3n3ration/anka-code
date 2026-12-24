"""Commands of the user that run before and after tools, and when a request is done.

They run with the user's own access, so they are only read from the personal
settings, never from a project.
"""

from __future__ import annotations

import asyncio
import json
import threading
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from anka.execution.isolation import run_unrestricted

HOOK_SECONDS = 60.0
MAX_ANSWER_CHARS = 4_000


class Hooks:
    """Each hook gets a JSON object as its input; exit code 0 means "go ahead"."""

    def __init__(
        self,
        before_tool: Optional[Mapping[str, str]] = None,
        after_tool: Optional[Mapping[str, str]] = None,
        done: Sequence[str] = (),
    ) -> None:
        self.before_tool = dict(before_tool or {})
        self.after_tool = dict(after_tool or {})
        self.done = list(done)

    async def before(self, name: str, args: Dict[str, Any], root: Path, mode: str) -> str:
        """Return why the call must not happen, or nothing.

        A hook that breaks stops the call as well: it may be there to protect something.
        """
        return await self._first_problem(self.before_tool, "before_tool", name, args, root, mode)

    async def after(
        self, name: str, args: Dict[str, Any], root: Path, mode: str, failed: bool
    ) -> str:
        """Return what the model should hear about the finished call, or nothing."""
        return await self._first_problem(
            self.after_tool, "after_tool", name, args, root, mode, failed=failed
        )

    async def finished(self, root: Path, status: str, changed: List[str], text: str) -> List[str]:
        """Run the hooks for a finished request; return the ones that failed."""
        event = {"event": "done", "project": str(root), "status": status}
        problems = []
        for command in self.done:
            problem = await _run(command, root, {**event, "changed": changed, "text": text})
            if problem:
                problems.append(f"{command}: {problem}")
        return problems

    async def _first_problem(
        self,
        hooks: Dict[str, str],
        event: str,
        name: str,
        args: Dict[str, Any],
        root: Path,
        mode: str,
        **more: Any,
    ) -> str:
        for patterns, command in hooks.items():
            if any(fnmatchcase(name, pattern.strip()) for pattern in patterns.split(",")):
                about = {"event": event, "project": str(root), "mode": mode, "tool": name}
                problem = await _run(command, root, {**about, "arguments": args, **more})
                if problem:
                    return problem
        return ""


async def _run(command: str, root: Path, event: Dict[str, Any]) -> str:
    """Return what the hook said when it did not agree."""
    cancelled = threading.Event()
    data = json.dumps(event, ensure_ascii=False).encode("utf-8", errors="replace")
    task = asyncio.ensure_future(
        asyncio.to_thread(run_unrestricted, command, root, HOOK_SECONDS, cancelled, None, data)
    )
    try:
        result = await asyncio.shield(task)
    except asyncio.CancelledError:
        cancelled.set()
        await asyncio.wait({task}, timeout=5)
        if task.done():
            task.exception()
        raise
    except (OSError, RuntimeError) as exc:
        return f"the hook could not run: {exc}"
    if result.timed_out:
        return f"the hook took longer than {HOOK_SECONDS:.0f} seconds"
    if result.returncode == 0:
        return ""
    return result.output.strip()[:MAX_ANSWER_CHARS] or f"exit code {result.returncode}"
