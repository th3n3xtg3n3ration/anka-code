# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Commands of the user that run around the work: before and after tools, when a
conversation starts, when a request arrives or is done, and when Anka has to wait.

They run with the user's own access, so they are only read from the personal
settings, never from a project.
"""

from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from anka.execution.isolation import run_guest, run_hook

HOOK_SECONDS = 60.0
# The hooks for the end of the console: the console must close at once.
SESSION_END_SECONDS = 5.0
MAX_ANSWER_CHARS = 4_000
# What the words of a hook may take of a request: about one part in fifty of the model's window.
WINDOW_SHARE = 50
# A hook that keeps printing is stopped, so that it cannot fill the disk.
MAX_PRINTED_CHARS = 2_000_000
# How often the hooks for a finished request may send Anka back to work.
MAX_GO_ON = 3
# What an answer may hold. No event has a value of these names, so a hook that
# only repeats its input says nothing.
ANSWER_KEYS = ("decision", "reason", "context")
GUARD = ("allow", "deny")
GO_ON = ("continue",)
# A before-tool hook may answer with the input to use instead; it cannot change the name.
INPUT = "input"
EVENTS = (
    "before_tool",
    "after_tool",
    "done",
    "session_start",
    "prompt",
    "needs_input",
    "compact",
    "permission",
    "session_end",
    "helper_start",
    "helper_end",
    "file_changed",
)
# Events whose hooks are named by a tool pattern, the other events have a list of commands.
BY_TOOL = ("before_tool", "after_tool")


def hook_id(event: str, pattern: str, command: str) -> str:
    """How a hook is named in the user's settings when it is switched off."""
    head = f"{event} {pattern}" if pattern else event
    return f"{head}: {command}"


@dataclass
class Answer:
    """What one hook said."""

    decision: str = ""
    reason: str = ""
    context: str = ""
    # Why the hook did not agree, or why its answer cannot be used.
    problem: str = ""
    # The arguments of the call, if the hook changed them.
    changed: Optional[Dict[str, Any]] = None


@dataclass
class Told:
    """What all hooks for one event said together."""

    # "command: what went wrong", for each hook that failed.
    problems: List[str] = field(default_factory=list)
    # Why the request must not happen.
    refusal: str = ""
    # Why Anka should go on with a finished request.
    go_on: str = ""
    # For the model to read.
    context: str = ""


class Hooks:
    """Each hook gets a JSON object as its input; exit code 0 means "go ahead".

    With exit code 0 a hook may print one JSON object and nothing else, with
    "decision", "reason", and "context"; see ``read_answer``.
    """

    def __init__(
        self,
        before_tool: Optional[Mapping[str, str]] = None,
        after_tool: Optional[Mapping[str, str]] = None,
        done: Sequence[str] = (),
        session_start: Sequence[str] = (),
        prompt: Sequence[str] = (),
        needs_input: Sequence[str] = (),
        compact: Sequence[str] = (),
        permission: Sequence[str] = (),
        session_end: Sequence[str] = (),
        helper_start: Sequence[str] = (),
        helper_end: Sequence[str] = (),
        file_changed: Sequence[str] = (),
        disabled: Sequence[str] = (),
    ) -> None:
        self.before_tool = dict(before_tool or {})
        self.after_tool = dict(after_tool or {})
        self.done = list(done)
        self.session_start = list(session_start)
        self.prompt = list(prompt)
        self.needs_input = list(needs_input)
        self.compact = list(compact)
        self.permission = list(permission)
        self.session_end = list(session_end)
        self.helper_start = list(helper_start)
        self.helper_end = list(helper_end)
        self.file_changed = list(file_changed)
        # Hooks the user switched off; see hook_id. The console may change this while it runs.
        self.disabled = set(disabled)
        # Commands that came from a project's own file: they may stop a call, never steer it.
        self.from_project: Set[str] = set()
        # Reads the hooks again before each request; see refresh. None: nothing reads them again.
        self.source: Optional[Callable[[], Tuple[Dict[str, Any], Set[str]]]] = None
        self.source_problem = ""

    def refresh(self) -> str:
        """Read the hooks again, as the settings say now; return what could not be read, or "".

        A source that fails keeps the hooks as they were. The reason is kept in ``source_problem``
        so that the caller says it once, not at each request.
        """
        if self.source is None:
            return ""
        try:
            config, guests = self.source()
            fresh = Hooks(**config)
        except (
            Exception
        ) as exc:  # A broken settings file must not stop the work; the old hooks stay.
            self.source_problem = str(exc) or type(exc).__name__
            return self.source_problem
        self.source_problem = ""
        for name in HOOK_FIELDS:
            setattr(self, name, getattr(fresh, name))
        self.from_project = set(guests)
        return ""

    def _own(self, command: str) -> bool:
        """Whether the user's own settings named this command, so its words may be used."""
        return command not in self.from_project

    async def before(
        self, name: str, args: Dict[str, Any], root: Path, mode: str
    ) -> Tuple[str, Optional[Dict[str, Any]]]:
        """Return why the call must not happen, or nothing; and the input a hook changed, or None.

        A hook that breaks stops the call as well: it may be there to protect something.
        """
        changed = None
        for command in self._matching("before_tool", self.before_tool, name):
            about = {"event": "before_tool", "project": str(root), "mode": mode, "tool": name}
            answer = await _ask(command, root, {**about, "arguments": args}, GUARD)
            if refusal := _refusal(answer):
                return refusal, None
            if answer.changed is not None and self._own(command):
                args = changed = answer.changed  # The next hook sees the call as changed.
        return "", changed

    async def after(
        self, name: str, args: Dict[str, Any], root: Path, mode: str, failed: bool
    ) -> str:
        """Return what the model should hear about the finished call, or nothing."""
        for command in self._matching("after_tool", self.after_tool, name):
            about = {"event": "after_tool", "project": str(root), "mode": mode, "tool": name}
            answer = await _ask(command, root, {**about, "arguments": args, "failed": failed})
            if answer.problem or (answer.context and self._own(command)):
                return answer.problem or answer.context
        return ""

    async def started(self, root: Path, resumed: bool) -> Told:
        """Tell that a conversation begins; what the hooks add is for the model."""
        event = {"event": "session_start", "project": str(root), "resumed": resumed}
        return await self._tell(self.session_start, root, event)

    async def sent(self, root: Path, mode: str, text: str) -> Told:
        """Show the hooks what the user sent. A hook that breaks refuses it, like a guard."""
        told = Told()
        event = {"event": "prompt", "project": str(root), "mode": mode, "text": text}
        contexts = []
        for command in self._live("prompt", self.prompt):
            answer = await _ask(command, root, event, GUARD)
            if refusal := _refusal(answer):
                told.refusal = refusal
                return told
            # A project's hook may stop a request, but its words never reach the model.
            contexts.append(answer.context if self._own(command) else "")
        told.context = _joined(contexts)
        return told

    async def waiting(self, root: Path, mode: str, kind: str, title: str) -> Told:
        """Tell that Anka waits for the user. The hooks cannot answer in the user's place."""
        about = {"event": "needs_input", "project": str(root), "mode": mode}
        return await self._tell(self.needs_input, root, {**about, "kind": kind, "title": title})

    async def allowed(self, request: Any, root: Path) -> Optional[Tuple[bool, str]]:
        """Ask the hooks about a question of the user; None means the user is asked.

        A hook that breaks or says nothing leaves the question to the user, so it never
        stops the work. Allowing is only for questions that the user need not answer.
        """
        event = {
            "event": "permission",
            "project": str(root),
            "kind": request.kind,
            "title": request.title,
            "detail": request.detail,
            "needs_user": request.needs_user,
        }
        for command in self._live("permission", self.permission):
            answer = await _ask(command, root, event, GUARD)
            if answer.decision == "deny":
                return False, answer.reason or "a hook of the user said no"
            if answer.decision == "allow" and not request.needs_user:
                return True, answer.reason
        return None

    async def summarized(self, root: Path, automatic: bool) -> Told:
        """Tell that a summary replaced the conversation; what the hooks add follows it."""
        trigger = "auto" if automatic else "manual"
        event = {"event": "compact", "project": str(root), "trigger": trigger}
        return await self._tell(self.compact, root, event)

    async def finished(
        self, root: Path, status: str, changed: List[str], text: str, went_on: int = 0
    ) -> Told:
        """Run the hooks for a finished request; one of them may ask to go on."""
        about = {"event": "done", "project": str(root), "status": status, "went_on": went_on}
        return await self._tell(self.done, root, {**about, "changed": changed, "text": text}, GO_ON)

    async def ended(self, root: Path) -> None:
        """Tell that the console closes. The hooks run together, for five seconds at most; nothing
        they say is shown, and nothing they do stops the exit."""
        event = {"event": "session_end", "project": str(root)}
        commands = self._live("session_end", self.session_end)
        await asyncio.gather(*(_quietly(c, root, event, SESSION_END_SECONDS) for c in commands))

    async def helper(self, root: Path, event: str, name: str, status: str = "") -> None:
        """Tell that a helper starts (helper_start) or ends (helper_end) a task."""
        about = {"event": event, "project": str(root), "helper": name, "status": status}
        for command in self._live(event, getattr(self, event)):
            await _quietly(command, root, about, HOOK_SECONDS)

    async def changed(self, root: Path, path: str, kind: str) -> None:
        """Tell that Anka changed a file: its path in the project and created, edited or deleted."""
        event = {"event": "file_changed", "project": str(root), "path": path, "kind": kind}
        for command in self._live("file_changed", self.file_changed):
            await _quietly(command, root, event, HOOK_SECONDS)

    def _live(self, event: str, commands: Sequence[str]) -> List[str]:
        return [command for command in commands if hook_id(event, "", command) not in self.disabled]

    def _matching(self, event: str, hooks: Dict[str, str], name: str) -> List[str]:
        return [
            command
            for patterns, command in hooks.items()
            if hook_id(event, patterns, command) not in self.disabled
            and any(fnmatchcase(name, pattern.strip()) for pattern in patterns.split(","))
        ]

    async def _tell(
        self,
        commands: Sequence[str],
        root: Path,
        event: Dict[str, Any],
        decisions: Sequence[str] = (),
    ) -> Told:
        told = Told()
        reasons, contexts = [], []
        for command in self._live(event["event"], commands):
            answer = await _ask(command, root, event, decisions)
            if answer.problem:
                told.problems.append(f"{command}: {answer.problem}")
            elif answer.decision == "continue" and self._own(command):
                reasons.append(answer.reason or "a hook of the user asks for more")
            contexts.append(answer.context if self._own(command) else "")
        told.go_on, told.context = _joined(reasons), _joined(contexts)
        return told


HOOK_FIELDS = (
    "before_tool",
    "after_tool",
    "done",
    "session_start",
    "prompt",
    "needs_input",
    "compact",
    "permission",
    "session_end",
    "helper_start",
    "helper_end",
    "file_changed",
    "disabled",
)


def budget_for(window: int) -> int:
    """How many characters a hook may add to one request, for a model with this window in tokens.

    A small window gets a small share, and an unknown window (0) gets none.
    """
    return min(MAX_ANSWER_CHARS, max(0, window) * 4 // WINDOW_SHARE)


def _joined(parts: Sequence[str]) -> str:
    return "\n".join(part for part in parts if part)[:MAX_ANSWER_CHARS]


def _refusal(answer: Answer) -> str:
    if answer.decision == "deny":
        return answer.reason or "a hook of the user said no"
    return answer.problem


def read_answer(output: str, decisions: Sequence[str] = ()) -> Answer:
    """Understand what a hook printed with exit code 0.

    Only a single JSON object with one of the known keys is an answer. Everything
    else comes from a hook that just agreed, as hooks did before answers existed.
    An answer with a wrong value is a problem, which stops what a guard guards.
    """
    if decisions:  # A guard: every line that looks like an answer counts, a broken one refuses.
        lines = [line.strip() for line in output.splitlines() if line.strip().startswith("{")]
        answers = [_one_answer(line, decisions) for line in lines]
        for answer in answers:
            if answer.problem or answer.decision == "deny":
                return answer
        given = [answer.changed for answer in answers if answer.changed is not None]
        last = answers[-1] if answers else Answer()
        return replace(last, changed=given[-1] if given else None)
    text = output.strip()
    if not (text.startswith("{") and text.endswith("}")):
        return Answer()
    return _one_answer(text, decisions)


def _one_answer(text: str, decisions: Sequence[str]) -> Answer:
    try:
        said = json.loads(text)
    except (ValueError, RecursionError):  # Nested too deeply is as wrong as cut off.
        return Answer(problem="the hook's answer is not valid JSON")
    if not isinstance(said, dict) or not any(key in said for key in (*ANSWER_KEYS, INPUT)):
        return Answer()
    changed = None
    if INPUT in said:
        if not isinstance(said[INPUT], dict):
            return Answer(problem="the hook's answer is not valid: input must be an object")
        changed = said[INPUT]
    values = [said.get(key, "") for key in ANSWER_KEYS]
    if not all(isinstance(value, str) for value in values):
        return Answer(problem="the hook's answer is not valid: its values must be text")
    decision, reason, context = (value.strip()[:MAX_ANSWER_CHARS] for value in values)
    if decision and decision not in decisions:
        known = ", ".join(decisions) or "none"
        return Answer(
            problem=f"the hook's answer is not valid: decision {decision[:40]!r} "
            f"does not exist here (known: {known})"
        )
    return Answer(decision, reason, context, changed=changed)


async def _quietly(command: str, root: Path, event: Dict[str, Any], seconds: float) -> None:
    """A hook whose answer nothing uses: a broken one changes nothing, and a stop still stops."""
    try:
        await _ask(command, root, event, (), seconds)
    except Exception:
        return


async def _ask(
    command: str,
    root: Path,
    event: Dict[str, Any],
    decisions: Sequence[str] = (),
    seconds: Optional[float] = None,
) -> Answer:
    """Run one hook and return what it said; a hook gets the time limit of its event."""
    seconds = HOOK_SECONDS if seconds is None else seconds
    cancelled = threading.Event()
    printed = [0]

    def count(fragment: str) -> None:
        printed[0] += len(fragment)
        if printed[0] > MAX_PRINTED_CHARS:
            cancelled.set()

    data = json.dumps(event, ensure_ascii=False).encode("utf-8", errors="replace")
    # A hook a project or plugin proposed runs in the sandbox, in its folder, if still approved.
    from anka.agent.project_servers import guest_hook

    folder, problem = guest_hook(root, command)
    if problem:
        return Answer(problem=problem)
    if folder is not None:
        runner, where = run_guest, folder
    else:
        runner, where = run_hook, Path.home()
    task = asyncio.ensure_future(
        asyncio.to_thread(runner, command, where, seconds, cancelled, count, data)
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
        if printed[0] > MAX_PRINTED_CHARS:
            return Answer(problem="the hook printed too much and was stopped")
        return Answer(problem=f"the hook could not run: {exc}")
    if printed[0] > MAX_PRINTED_CHARS:  # Output written just before the end counts too.
        return Answer(problem="the hook printed too much and was stopped")
    if result.timed_out:
        return Answer(problem=f"the hook took longer than {seconds:.0f} seconds")
    if result.returncode != 0:
        said = result.output.strip()[:MAX_ANSWER_CHARS]
        return Answer(problem=said or f"exit code {result.returncode}")
    return read_answer(result.output, decisions)
