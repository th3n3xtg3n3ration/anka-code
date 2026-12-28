# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""How a task looks that runs without a prompt: `anka run`, `anka work`, `/work`."""

from __future__ import annotations

import time
from io import StringIO
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from rich.console import Console, Group, RenderableType
from rich.text import Text

from anka.agent.events import Approval, Decision
from anka.cli.language import t
from anka.cli.ui.agent_view import OUTPUT_LINES, AgentView
from anka.cli.ui.live import LiveRegion
from anka.cli.ui.palette import LOOK
from anka.cli.ui.screen import plain
from anka.cli.ui.style import make_console, printable
from anka.execution.validation import ValidationStatus

FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


class SideBySide:
    """Keep the steps of parallel tasks apart: each is shown as a whole at its end."""

    def __init__(self, console: Console) -> None:
        self.console = console
        self.running: Dict[str, Tuple[str, Any]] = {}

    def console_for_one(self) -> Console:
        quiet = make_console(StringIO())
        quiet.width = self.console.width
        return quiet

    def started(self, task: Any, executor: Any) -> None:
        self.running[task.id] = (task.description, executor)
        self.console.print(
            Text.assemble(
                ("▸ ", LOOK.accent), (f"{task.id} ", LOOK.muted), _short(task.description)
            )
        )

    def finished(self, task: Any) -> None:
        _description, executor = self.running.pop(task.id)
        title = Text.assemble((f"{task.id} ", LOOK.muted), (_short(task.description), "bold"))
        self.console.print()
        self.console.print(title)
        self.console.print(Text.from_ansi(executor.console.file.getvalue()))

    def render(self) -> Optional[RenderableType]:
        lines = []
        for description, executor in self.running.values():
            status = executor.view.status()
            lines.append(
                Text.assemble(
                    ("● ", LOOK.accent),
                    _short(description),
                    (f"  {status.title} {status.detail}", LOOK.muted),
                    no_wrap=True,
                    overflow="ellipsis",
                )
            )
        return Group(*lines) if lines else None


def _short(description: str) -> str:
    text = " ".join(printable(description).split())
    return text if len(text) <= 50 else f"{text[:49]}…"


class TaskView(AgentView):
    """Print the same steps as the console, but never wait for an answer."""

    STOP_HINT = "Ctrl+C stops"
    SWITCH_HINT = ""
    DETAILS_HINT = ""
    QUIET = False  # There are no keys to ask for more.

    def __init__(self, console: Console) -> None:
        # There is no prompt; this holds the little that the steps look at.
        screen: Any = SimpleNamespace(state=SimpleNamespace(mode="auto"), waiting=[])
        super().__init__(console, screen)
        self._live: Optional[LiveRegion] = None

    def start_live(self) -> None:
        """Draw the running step here; the console draws it in its own frame."""
        if self.console.is_terminal and self._live is None:
            self._live = LiveRegion(self.console, self._frame)
            self._live.start()

    def end(self) -> None:
        live, self._live = self._live, None
        if live is not None:
            live.stop()
        super().end()

    def _frame(self) -> RenderableType:
        status = self.status()
        mark = FRAMES[int(time.monotonic() * 10) % len(FRAMES)]
        line = Text.assemble(
            (f"{mark} ", LOOK.accent),
            (status.title, "bold"),
            (f"  {status.detail}", LOOK.muted),
            no_wrap=True,
            overflow="ellipsis",
        )
        if status.step:
            line.append(f" · {status.done}/{status.steps} {status.step}", style=LOOK.muted)
        above = self.render()
        return Group(above, line) if above is not None else Group(Text(""), line)

    async def approve(self, request: Approval) -> Decision:
        return Decision(allowed=False)

    async def ask(self, question: str, options: Any) -> Optional[str]:
        return None

    def take_messages(self) -> List[str]:
        return []

    def tests(self, report: Any, attempt: int) -> None:
        if report.status is ValidationStatus.NOT_RUN:
            # Unlike in a conversation, this decides what happens to the change.
            self._block(
                self._headline("Tests did not run", note=t(report.reason), color=LOOK.muted)
            )
            return
        super().tests(report, attempt)

    def condition(
        self, command: str, met: bool, reason: str, output: str, number: int = 0, count: int = 0
    ) -> None:
        """Say how the user's own command ended, before the work or after a round."""
        when = t("round {number} of {count}", number=number, count=count) if number else ""
        note = " · ".join(part for part in (when, printable(reason)) if part)
        title, color = ("Condition holds", LOOK.good) if met else ("Condition fails", LOOK.bad)
        first, *more = command.splitlines() or [""]
        self._block(self._headline(title, first + (" …" if more else ""), note, color, 200))
        if met:
            return
        for line in printable(plain(output)).strip().splitlines()[-OUTPUT_LINES:]:
            self._line(("  │ ", LOOK.faint), (line, LOOK.muted))

    def failed(self, reason: str) -> None:
        self._block(
            Text.assemble((f"✗ {t('Task failed')}: ", LOOK.bad), printable(t(reason))),
            Text(f"  {t('No files were changed.')}", style=LOOK.muted),
        )
