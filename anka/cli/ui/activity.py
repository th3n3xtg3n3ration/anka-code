"""Live view of work in progress."""

from __future__ import annotations

import time
from typing import List, Optional

from rich.console import Console, Group, RenderableType
from rich.text import Text

from anka.cli.ui.live import LiveRegion
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import duration, printable

FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
PREVIEW_LINES = 8
QUIET_SECONDS = 6.0


class ActivityManager:
    """Show finished steps, the running step, and what the model is writing.

    The view disappears when the work ends; only results stay on screen.
    """

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()
        self._live: Optional[LiveRegion] = None
        self._reset()

    def _reset(self) -> None:
        self.message = ""
        self.done: List[str] = []
        self.model = ""
        self.output = ""
        self.reasoning = ""
        self.step_started = self.started = self.last_output = time.monotonic()

    def start(self, message: str) -> None:
        """Begin a new activity with its first step."""
        self.stop()
        self._reset()
        self.message = message
        if self.console.is_terminal:
            self._live = LiveRegion(self.console, self.render)
            self._live.start()

    def update(self, message: str) -> None:
        """Finish the running step and begin the next one."""
        if not self.message:
            self.start(message)
            return
        if message == self.message:
            return
        now = time.monotonic()
        self.done.append(f"{self.message}  {duration(now - self.step_started)}")
        self.message, self.step_started, self.last_output = message, now, now
        self.output = self.reasoning = self.model = ""

    def stream(self, kind: str, fragment: str) -> None:
        """Receive model output; see ``GatewayRequest.on_stream``."""
        if kind == "start":
            if self.model and fragment != self.model:
                self.done.append(f"{self.model} did not answer, switched to {fragment}")
            self.model, self.output, self.reasoning = fragment, "", ""
        elif kind == "reasoning":
            self.reasoning = (self.reasoning + fragment)[-2_000:]
        else:
            self.output += fragment
        self.last_output = time.monotonic()

    def finish(self) -> None:
        """Remove the view."""
        self.stop()

    def stop(self) -> None:
        live, self._live = self._live, None
        self.message = ""
        if live is not None:
            live.stop()

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def render(self) -> RenderableType:
        """Draw the current state."""
        now = time.monotonic()
        rows: List[RenderableType] = [
            Text.assemble(("✓ ", LOOK.good), (step, LOOK.muted), no_wrap=True, overflow="ellipsis")
            for step in self.done[-6:]
        ]
        details = [duration(now - self.step_started)]
        writing = self.message.startswith(("Writing", "Repairing", "Refining"))
        lines = printable(self.output).splitlines()
        if self.output and writing:
            details.append(f"{len(lines)} line{'' if len(lines) == 1 else 's'}")
        if self.model:
            details.append(self.model)
        frame = FRAMES[int(now * 10) % len(FRAMES)]
        rows.append(
            Text.assemble(
                (f"{frame} ", LOOK.accent),
                (self.message, "bold"),
                (f"  {' · '.join(details)}", LOOK.muted),
                no_wrap=True,
                overflow="ellipsis",
            )
        )
        if writing and lines:
            shown = [line for line in lines if not line.startswith("```")][-PREVIEW_LINES:]
        elif self.reasoning and not self.output:
            shown = [" ".join(printable(self.reasoning).split())[-(self.console.width - 8) :]]
        else:
            shown = []
        for line in shown:
            rows.append(
                Text.assemble(
                    ("  │ ", LOOK.faint), (line, LOOK.muted), no_wrap=True, overflow="ellipsis"
                )
            )
        if self.model and now - self.last_output > QUIET_SECONDS:
            rows.append(
                Text(
                    f"  {self.model} has been quiet for {now - self.last_output:.0f}s"
                    " · Ctrl+C stops · /model switches",
                    style=LOOK.warn,
                    no_wrap=True,
                    overflow="ellipsis",
                )
            )
        return Group(*rows)
