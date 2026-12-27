# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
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
MAX_AGENTS = 20
MAX_AGENT_TASK_CHARS = 120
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
        # Told when free requests rest, so that a queued task can show it.
        self.on_free_wait: Optional[Callable[[Optional[float]], None]] = None
        self.path: Optional[Path] = None
        # The conversation this run belongs to, so that /all can show and resume it.
        self.session_id = ""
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
                "session_id": self.session_id,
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

    def free_wait(self, back_at: Optional[float]) -> None:
        self.inner.free_wait(back_at)
        if self.on_free_wait is not None:
            self.on_free_wait(back_at)

    def message(self, text: str) -> None:
        self.inner.message(text)

    def tool_started(self, name: str, args: Dict[str, Any]) -> None:
        self.inner.tool_started(name, args)
        self._update(current_tool=self._text(name), current_target=self._target(args))
        if name in SUBAGENT_TOOLS:
            agents = list(self._doc.get("subagents", []))
            agents.extend(self._agents_of(name, args))
            self._update(subagents=agents[-MAX_AGENTS:], force=True)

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
        agents = [dict(agent) for agent in self._doc.get("subagents", [])]
        finished_agents = name in SUBAGENT_TOOLS
        if finished_agents:
            failed = bool(getattr(outcome, "failed", False))
            for agent in agents:
                if agent.get("tool") == name and agent.get("status") == "running":
                    agent["status"] = "failed" if failed else "done"
        self._update(
            force=finished_agents,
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
        self._update(plan=rows, force=True)

    def working(self, label: str) -> None:
        self.inner.working(label)
        self._update(current_label=self._text(label))

    def notice(self, text: str) -> None:
        self.inner.notice(text)

    def tests(self, report: Any, attempt: int) -> None:
        self.inner.tests(report, attempt)

    def proof(self, proven: bool) -> None:
        self.inner.proof(proven)

    def kept_tests(self, results) -> None:
        self.inner.kept_tests(results)

    def site_check(self, result) -> None:
        self.inner.site_check(result)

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

    def _text(self, value: Any, limit: int = MAX_TEXT_CHARS) -> str:
        return hide_known(clean_text(str(value), limit), self._secrets)

    def _target(self, args: Any) -> str:
        """What the tool works on: its file, command or query, if it names one."""
        if not isinstance(args, dict):
            return ""
        for key in ("path", "command", "query", "pattern"):
            value = args.get(key)
            if isinstance(value, str) and value:
                return self._text(value)
        return ""

    def _agents_of(self, name: str, args: Any) -> List[Dict[str, str]]:
        """One entry per sub-agent task of a call: who runs it, and what it is asked to do."""
        if not isinstance(args, dict):
            return []
        if name == "research":
            pairs = [("helper", question) for question in args.get("questions") or []]
        elif name == "ask_agent":
            pairs = [(args.get("agent") or "agent", args.get("task"))]
        else:  # delegate: a list of tasks, or one task in the old form
            raw = args.get("tasks")
            if raw is None and args.get("task") is not None:
                raw = [{"task": args.get("task"), "agent": args.get("agent")}]
            if isinstance(raw, dict):
                raw = [raw]
            pairs = []
            for entry in raw if isinstance(raw, list) else []:
                if isinstance(entry, dict):
                    pairs.append(
                        (entry.get("agent") or entry.get("name") or "agent", entry.get("task"))
                    )
        agents = []
        for agent, task in pairs[:MAX_AGENTS]:
            agents.append(
                {
                    "name": self._text(agent, 40),
                    "task": self._text(task or "", MAX_AGENT_TASK_CHARS),
                    "status": "running",
                    "tool": self._text(name, 40),
                }
            )
        return agents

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
