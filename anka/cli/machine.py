# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What a program reads that follows `anka run --events`: one JSON object per line."""

from __future__ import annotations

import json
import math
import os
import re
import sys
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Sequence

from rich.console import Console

from anka.cli.credentials import CredentialManager
from anka.cli.free_notes import show_move
from anka.cli.ui.task_view import TaskView
from anka.execution.autonomous import TaskOutcome

# Raised when a field changes its meaning; new fields and new types do not raise it.
VERSION = 1
MAX_RESULT_CHARS = 4_000
MAX_ARGUMENT_CHARS = 2_000
MAX_DEPTH = 30
# 2 is what the command line itself uses for options it cannot accept. Every other failure is
# 1 or a code of its own in EXIT_CODES; the table is listed in docs/usage.md.
BAD_INPUT = 2
EXIT_CODES = {
    "error": 1,
    "tests": 3,
    "budget": 4,
    "declined": 5,
    "overtaken": 6,
    "timeout": 7,
    "schema": 8,
    "interrupted": 9,
    "no_model": 10,
}
# A part of the name ends like this: OPENAI_API_KEY and AUTHTOKEN, but not KEYBOARD_LAYOUT.
SECRET_NAME = re.compile(
    r"(?:^|_)[A-Z0-9]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIALS?)(?:_|$)", re.IGNORECASE
)
MIN_SECRET_CHARS = 8
HIDDEN = "[secret]"


def exit_code(outcome: TaskOutcome) -> int:
    """0 only for a task that succeeded; each kind of failure has a code of its own."""
    return 0 if outcome.succeeded else EXIT_CODES.get(outcome.failure, 1)


def known_secrets() -> List[str]:
    """The keys Anka holds and what the environment names like one, longest first."""
    values = set()
    try:
        held = vars(CredentialManager().load_credentials())
    except Exception:  # Unreadable keys are no reason to print anything unfiltered.
        held = {}
    values.update(value for name, value in held.items() if name.endswith("_key"))
    values.update(value for name, value in os.environ.items() if SECRET_NAME.search(name))
    found = {value for value in values if isinstance(value, str)}
    return sorted((v for v in found if len(v) >= MIN_SECRET_CHARS), key=len, reverse=True)


class EventStream:
    """Write the events; nothing else may share their pipe."""

    def __init__(self, out: Any, secrets: Sequence[str] = ()) -> None:
        self.out = out
        self.secrets = list(secrets)
        # The reader went away. The task goes on, as it does when nobody reads --json.
        self.broken = False

    def send(self, kind: str, cap: int = 0, **fields: Any) -> None:
        """Write one event. ``cap`` shortens every text in it to that many characters."""
        event = {"type": kind, **self._clean(fields, cap, 0)}
        # Only ASCII: no reader splits a line early, and no encoding of a pipe can fail.
        line = json.dumps(event, ensure_ascii=True, allow_nan=False)
        if self.broken:
            return
        try:
            self.out.write(f"{line}\n")
            self.out.flush()
        except (OSError, ValueError):
            self.broken = True

    def hide(self, text: str) -> str:
        for secret in self.secrets:
            text = text.replace(secret, HIDDEN)
        return text

    def _clean(self, value: Any, cap: int, depth: int) -> Any:
        """Make a value safe to print: no secrets, nothing that is not JSON."""
        if isinstance(value, str):
            text = self.hide(value)
            return f"{text[:cap]}…" if cap and len(text) > cap else text
        if value is None or isinstance(value, (bool, int)):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else None
        if depth >= MAX_DEPTH:
            return "…"
        if isinstance(value, dict):
            return {
                self.hide(str(name)): self._clean(part, cap, depth + 1)
                for name, part in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [self._clean(part, cap, depth + 1) for part in value]
        return self._clean(str(value), cap, depth)

    def result(self, outcome: TaskOutcome) -> None:
        """The last line: all that --json gives, and how the command ends."""
        code = exit_code(outcome)
        self.send("result", **outcome.to_dict(), is_error=code != 0, exit_code=code)


@contextmanager
def stdout_for_events() -> Iterator[Any]:
    """Keep standard output for the events; whatever else writes there lands on stderr.

    That holds for programs Anka starts as well, where the system lets it be arranged.
    """
    out = sys.stdout
    out.flush()
    stream, kept, number = out, None, -1
    try:
        number = out.fileno()
        kept = os.dup(number)
        os.dup2(sys.stderr.fileno(), number)
        stream = os.fdopen(kept, "w", encoding="utf-8", newline="\n", closefd=False)
    except (OSError, ValueError, AttributeError):  # No real pipe, as in tests.
        if kept is not None:
            os.close(kept)
            kept = None
    sys.stdout = sys.stderr
    try:
        yield stream
    finally:
        sys.stdout = out
        if kept is not None:
            try:
                stream.flush()
            except (OSError, ValueError):
                pass
            os.dup2(kept, number)
            os.close(kept)


class EventView(TaskView):
    """Show the steps as always, and tell them to the program that listens."""

    def __init__(self, console: Console, events: EventStream) -> None:
        super().__init__(console)
        self.events = events
        # How much of the reply in progress was sent as "text" already.
        self._sent = ""
        self._calls: Dict[int, int] = {}
        self._count = 0

    def stream(self, kind: str, fragment: str) -> None:
        if show_move(kind, fragment, self.notice):
            return
        super().stream(kind, fragment)
        if kind == "start":
            self._release(final=True)
            self._sent = ""
        elif kind == "text":
            # Without reasoning and tool calls written as text, like the console shows it.
            self._release(final=False)

    def _release(self, final: bool) -> None:
        """Send the new text, but hold back what could be the start of a secret.

        A secret split over two fragments is only hidden when it arrives whole; the held
        part is at most as long as the longest secret minus one, so no secret straddles it.
        """
        now = self.text
        if not now.startswith(self._sent):
            return
        longest = max((len(secret) for secret in self.events.secrets), default=1)
        keep = 0 if final else longest - 1
        upto = max(len(self._sent), len(now) - keep)
        if upto > len(self._sent):
            self.events.send("text", text=now[len(self._sent) : upto])
            self._sent = now[:upto]

    def message(self, text: str) -> None:
        self._release(final=True)
        super().message(text)
        self._sent = ""
        self.events.send("message", text=text)

    def tool_started(self, name: str, args: Dict[str, Any]) -> None:
        super().tool_started(name, args)
        self._count += 1
        self._calls[id(args)] = self._count
        self.events.send(
            "tool_start", MAX_ARGUMENT_CHARS, id=self._count, name=name, arguments=args
        )

    def tool_finished(self, name: str, args: Dict[str, Any], outcome: Any) -> None:
        super().tool_finished(name, args, outcome)
        content = outcome.content
        cut = len(content) > MAX_RESULT_CHARS
        # The end matters most in command output, the start everywhere else.
        part = content[-MAX_RESULT_CHARS:] if name == "run_command" else content[:MAX_RESULT_CHARS]
        command: Optional[Any] = outcome.command
        self.events.send(
            "tool_end",
            id=self._calls.pop(id(args), None),
            name=name,
            failed=bool(outcome.failed),
            declined=bool(outcome.declined),
            result=part,
            result_chars=len(content),
            result_truncated=cut,
            exit_code=command.returncode if command is not None else None,
        )

    def plan(self, steps: Sequence[Dict[str, str]]) -> None:
        super().plan(steps)
        self.events.send(
            "plan",
            steps=[
                {"step": item.get("step", ""), "status": item.get("status", "")} for item in steps
            ],
        )

    def working(self, label: str) -> None:
        super().working(label)
        self.events.send("working", label=label)

    def notice(self, text: str) -> None:
        super().notice(text)
        self.events.send("notice", text=text)

    def tests(self, report: Any, attempt: int) -> None:
        super().tests(report, attempt)
        self.events.send(
            "tests",
            status=report.status.value,
            reason=report.reason,
            commands=list(report.commands),
            repairs=attempt,
            affected_only=bool(report.affected_only),
            output=report.output[-MAX_RESULT_CHARS:],
            seconds=round(report.duration_seconds, 3),
        )
