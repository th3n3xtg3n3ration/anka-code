"""What a running conversation is doing, for `anka screen`.

While the console or `anka run` works, it keeps one small JSON file under
config_root()/live/ and removes it at the end. Writing wraps the agent's events
and never disturbs the work: any failure is ignored. Readers skip files whose
process is gone. Known keys and secrets are hidden before anything is written.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from anka.agent.events import AgentEvents, Approval, Decision
from anka.screen.privacy import clean_text, hide_known
from anka.workspace import atomic_write, config_root

LIVE_FOLDER = "live"
# Twice a second at most; the screen refreshes about as often.
MIN_INTERVAL_SECONDS = 0.5
MAX_TEXT_CHARS = 300
MAX_STEPS = 60
MAX_FILES = 200
# Tools that start another agent; the screen shows them as sub-agents.
SUBAGENT_TOOLS = ("research", "ask_agent", "delegate")


def live_directory() -> Path:
    return config_root() / LIVE_FOLDER


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _known_secrets() -> List[str]:
    try:
        from anka.cli.machine import known_secrets  # Imported late: the console has it anyway.

        return list(known_secrets())
    except Exception:  # Without the list, the redaction patterns still apply.
        return []


class LiveWatch(AgentEvents):
    """Passes every event on to ``inner`` and writes the state of the run beside it."""

    def __init__(
        self,
        inner: AgentEvents,
        workspace: Path,
        cost: Optional[Callable[[], float]] = None,
    ) -> None:
        self.inner = inner
        self.workspace = workspace
        self.cost = cost
        self.path: Optional[Path] = None
        self._secrets: List[str] = []
        self._last_write = 0.0
        self._doc: Dict[str, Any] = {}

    # Lifecycle ------------------------------------------------------------

    def begin(self, title: str, mode: str, model: str) -> None:
        """Start a file for a new run of the conversation."""
        try:
            folder = live_directory()
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.path = folder / f"{os.getpid()}-{secrets.token_hex(4)}.json"
            self._secrets = _known_secrets()
            self._doc = {
                "pid": os.getpid(),
                "workspace": str(self.workspace),
                "title": self._text(title),
                "mode": self._text(mode),
                "model": self._text(model),
                "started_at": _now(),
                "plan": [],
                "current_tool": "",
                "current_target": "",
                "current_label": "",
                "waiting": None,
                "changed_files": [],
                "subagents": [],
                "cost_usd": 0.0,
            }
            self._write(force=True)
        except Exception:  # The work goes on without the screen.
            self.path = None

    def end(self) -> None:
        """Remove the file: the run is over."""
        path, self.path = self.path, None
        if path is None:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    # Events --------------------------------------------------------------

    def stream(self, kind: str, fragment: str) -> None:
        self.inner.stream(kind, fragment)

    def message(self, text: str) -> None:
        self.inner.message(text)

    def tool_started(self, name: str, args: Dict[str, Any]) -> None:
        self.inner.tool_started(name, args)
        target = args.get("path") if isinstance(args, dict) else None
        self._update(
            current_tool=self._text(name),
            current_target=self._text(target) if isinstance(target, str) else "",
        )
        if name in SUBAGENT_TOOLS:
            agents = self._doc.get("subagents", [])
            agents.append({"name": self._text(name), "status": "running"})
            self._update(subagents=agents[-20:])

    def tool_output(self, fragment: str) -> None:
        self.inner.tool_output(fragment)

    def tool_finished(self, name: str, args: Dict[str, Any], outcome: Any) -> None:
        self.inner.tool_finished(name, args, outcome)
        changes = list(getattr(outcome, "changes", None) or [])
        single = getattr(outcome, "change", None)
        if single is not None:
            changes.append(single)
        files = list(self._doc.get("changed_files", []))
        for change in changes:
            path = self._text(getattr(change, "path", ""))
            if path and path not in files:
                files.append(path)
        agents = list(self._doc.get("subagents", []))
        if name in SUBAGENT_TOOLS:
            for agent in agents:
                if agent.get("name") == name and agent.get("status") == "running":
                    agent["status"] = "failed" if getattr(outcome, "failed", False) else "done"
                    break
        self._update(
            current_tool="",
            current_target="",
            changed_files=files[:MAX_FILES],
            subagents=agents,
        )

    def plan(self, steps: Sequence[Dict[str, str]]) -> None:
        self.inner.plan(steps)
        rows = [
            {"step": self._text(item.get("step", "")), "status": self._text(item.get("status", ""))}
            for item in steps[:MAX_STEPS]
            if isinstance(item, dict)
        ]
        self._update(plan=rows)

    def working(self, label: str) -> None:
        self.inner.working(label)
        self._update(current_label=self._text(label))

    def notice(self, text: str) -> None:
        self.inner.notice(text)

    def tests(self, report: Any, attempt: int) -> None:
        self.inner.tests(report, attempt)

    def proof(self, proven: bool) -> None:
        self.inner.proof(proven)

    def untested(self, places: str) -> None:
        self.inner.untested(places)

    async def approve(self, request: Approval) -> Decision:
        self._update(
            waiting={
                "kind": "approval",
                "about": self._text(request.kind),
                "text": self._text(request.title),
            },
            force=True,
        )
        try:
            return await self.inner.approve(request)
        finally:
            self._update(waiting=None, force=True)

    async def ask(self, question: str, options: Sequence[str]) -> Optional[str]:
        self._update(
            waiting={"kind": "question", "about": "", "text": self._text(question)}, force=True
        )
        try:
            return await self.inner.ask(question, options)
        finally:
            self._update(waiting=None, force=True)

    def take_messages(self) -> List[str]:
        return self.inner.take_messages()

    # Writing -------------------------------------------------------------

    def _text(self, value: Any) -> str:
        return hide_known(clean_text(str(value), MAX_TEXT_CHARS), self._secrets)

    def _update(self, force: bool = False, **fields: Any) -> None:
        if self.path is None:
            return
        try:
            self._doc.update(fields)
        except Exception:
            return
        self._write(force=force)

    def _write(self, force: bool = False) -> None:
        if self.path is None:
            return
        now = time.monotonic()
        if not force and now - self._last_write < MIN_INTERVAL_SECONDS:
            return
        self._last_write = now
        try:
            if self.cost is not None:
                self._doc["cost_usd"] = float(self.cost())
            self._doc["updated_at"] = _now()
            data = json.dumps(self._doc, ensure_ascii=False, indent=2).encode("utf-8")
            atomic_write(self.path, data)
        except Exception:  # A full disk or a removed folder must not stop the work.
            pass
