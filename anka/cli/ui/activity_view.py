# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The activity line above the box, and the panel that opens with Ctrl+T.

The panel only reads what activity.py holds: it touches no file and no process
while it draws. Keys and clicks are answered here and never reach the box.
"""

from __future__ import annotations

import asyncio
import sqlite3
import textwrap
from dataclasses import dataclass, field
from typing import Callable, List, Tuple

from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.mouse_events import MouseButton, MouseEvent, MouseEventType
from rich.cells import cell_len

from anka.cli.language import counted, t
from anka.cli.ui.activity import SAMPLE_SECONDS, Action, Activity, Step
from anka.cli.ui.style import clip, duration

# Lines of output under a running action, and at most under an opened one.
RUNNING_LINES = 3
OPENED_LINES = 200
MARK = {"done": "✓", "running": "▶", "open": "○", "pending": "○", "failed": "✗", "declined": "⊘"}


@dataclass
class Row:
    """One line of the panel. A row without a key is a heading that cannot be chosen."""

    key: str
    text: str
    style: str = "class:muted"
    seconds: float = -1.0  # Negative: no time is shown
    depth: int = 0
    lines: List[str] = field(default_factory=list)  # Output shown under the row
    expandable: bool = False
    # Shown whole, wrapped, when the row is opened; for a sentence that the list cuts.
    full: str = ""


class ActivityPanel:
    """The activity line, and the panel with its selection and opened rows."""

    def __init__(self, activity: Activity, invalidate: Callable[[], None] = lambda: None) -> None:
        self.activity = activity
        self.invalidate = invalidate
        self.open = False
        self.selected = ""
        self.expanded: set = set()

    # Keys and clicks ----------------------------------------------------

    def toggle(self) -> None:
        if self.open:
            self.close()
        else:
            self.show()

    def close(self) -> None:
        self.open = False
        self.invalidate()

    def show(self) -> None:
        """Open the panel, as "show me what you are doing" asks."""
        self.open = True
        self.selected = self._current()
        self.invalidate()

    def move(self, step: int) -> None:
        keys = [row.key for row in self.rows() if row.key]
        if keys:
            index = keys.index(self.selected) if self.selected in keys else 0
            self.selected = keys[max(0, min(len(keys) - 1, index + step))]
        self.invalidate()

    def enter(self) -> None:
        """Open or close the details of the chosen row, in place."""
        for row in self.rows():
            if row.key == self.selected and row.expandable:
                self.expanded ^= {row.key}
        self.invalidate()

    def click(self, key: str) -> None:
        self.selected = key
        self.enter()

    async def watch(self) -> None:
        """Beside the work: the only place that reads what runs, away from the keys."""
        while True:
            try:
                changed = await asyncio.to_thread(self.activity.sample)
            except (OSError, RuntimeError, sqlite3.Error):
                changed = False  # Busy or gone for a moment; the next look tells.
            if changed or (self.open and self.activity.programs):
                self.invalidate()
            await asyncio.sleep(SAMPLE_SECONDS)

    def _current(self) -> str:
        """The step in progress, else the last group, else the first row that can be chosen."""
        for index, step in enumerate(self.activity.steps):
            if step.status == "in_progress":
                return f"step{index}"
        if self.activity.groups:
            return f"group{len(self.activity.groups) - 1}"
        return next((row.key for row in self.rows() if row.key), "")

    # Rows ---------------------------------------------------------------

    def rows(self) -> List[Row]:
        act = self.activity
        now = act.clock()
        result: List[Row] = []
        plan = act.steps or act.groups
        if plan:
            done = sum(step.status == "done" for step in plan)
            result.append(Row("", f"{t('Plan')}  {done}/{len(plan)}", "class:title"))
            for index, step in enumerate(act.steps):
                result += self._step_rows(f"step{index}", step, now)
            if act.steps and act.groups:
                result.append(Row("", t("Other"), "class:title"))
            for index, group in enumerate(act.groups):
                result += self._step_rows(f"group{index}", group, now)
        if act.helpers:
            result.append(Row("", t("Helpers"), "class:title"))
            for index, action in enumerate(act.helpers):
                key = f"helper{index}"
                text = f"{self._mark(action)} {index + 1} {action.words}"
                result.append(self._action_row(key, text, action, now))
        if act.programs:
            result.append(Row("", t("Programs"), "class:title"))
            for index, (command, started) in enumerate(act.programs):
                text = f"{MARK['running']} {' '.join(command.split())}"
                result.append(Row(f"program{index}", text, "class:accent", now - started))
        if not result:
            if act.request:
                result.append(Row("", t("Thinking"), "class:muted"))
            else:
                result.append(Row("", t("Nothing is running now."), "class:muted"))
        return result

    def _step_rows(self, key: str, step: Step, now: float) -> List[Row]:
        if step.status == "in_progress" and not self.activity.request:
            mark, style = MARK["open"], "class:muted"  # Left open when the turn ended.
        else:
            mark = MARK.get(step.status, MARK["pending"])
            mark = MARK["running"] if step.status == "in_progress" else mark
            style = {"done": "class:good", "in_progress": "class:accent"}.get(
                step.status, "class:muted"
            )
        seconds = -1.0
        if step.actions and step.status == "done":
            seconds = step.ended - step.started
        elif step.actions and step.status == "in_progress" and self.activity.request:
            seconds = now - step.started
        expandable = bool(step.actions) or bool(step.titled)
        full = step.text if step.titled else ""
        rows = [Row(key, f"{mark} {step.text}", style, seconds, expandable=expandable, full=full)]
        if step.told and not step.titled:
            rows.append(
                Row(
                    f"{key}.say",
                    step.told,
                    "class:muted",
                    depth=1,
                    expandable=True,
                    full=step.told,
                )
            )
        if key in self.expanded:
            for index, action in enumerate(step.actions):
                text = f"{self._mark(action)} {action.words}{self._tail(action)}"
                rows.append(self._action_row(f"{key}.a{index}", text, action, now, depth=1))
        elif step.status == "in_progress" and step.actions and self.activity.request:
            last = len(step.actions) - 1
            text = f"{self._mark(step.actions[-1])} {step.actions[-1].words}"
            rows.append(self._action_row(f"{key}.a{last}", text, step.actions[-1], now, depth=1))
        return rows

    def _action_row(self, key: str, text: str, action: Action, now: float, depth: int = 0) -> Row:
        shown = action.output[-OPENED_LINES:] if key in self.expanded else []
        if not shown and action.running:
            shown = action.output[-RUNNING_LINES:]
        return Row(
            key,
            text,
            "class:bad" if action.failed else "class:muted",
            action.seconds(now),
            depth,
            shown,
            expandable=bool(action.output),
        )

    @staticmethod
    def _tail(action: Action) -> str:
        return f"  {action.detail}" if action.detail else ""

    @staticmethod
    def _mark(action: Action) -> str:
        if action.declined:
            return MARK["declined"]
        if action.running:
            return MARK["running"]
        return MARK["failed"] if action.failed else MARK["done"]

    # Drawing ------------------------------------------------------------

    def line(self, width: int) -> StyleAndTextTuples:
        """The line above the box: what runs, counted. Empty when nothing does."""
        counts = self.activity.counts()
        parts = []
        # The box itself says that the request runs; this line is for what runs beside it.
        if counts["tasks"] > 1 or not self.activity.request and counts["tasks"]:
            parts.append(counted(counts["tasks"], "{count} task running", "{count} tasks running"))
        if counts["helpers"]:
            parts.append(counted(counts["helpers"], "{count} helper", "{count} helpers"))
        if counts["programs"]:
            parts.append(counted(counts["programs"], "{count} program", "{count} programs"))
        if not parts:
            return []
        hint = t("Ctrl+T details")
        left = clip(f"▸ {' · '.join(parts)}", max(1, width - cell_len(hint) - 2))
        gap = " " * max(1, width - cell_len(left) - cell_len(hint))
        click = self._on_click(self.toggle)
        return [
            ("class:accent", left, click),
            ("", gap, click),
            ("class:muted", hint, click),
        ]

    def text(self, width: int, height: int) -> StyleAndTextTuples:
        """The panel, at most ``height`` lines, with the chosen row in view."""
        hint = t("Ctrl+T or esc closes")
        title = clip(t("What Anka is doing"), max(1, width - cell_len(hint) - 2))
        gap = " " * max(1, width - cell_len(title) - cell_len(hint))
        lines: List[Tuple[str, StyleAndTextTuples]] = [
            ("", [("class:title", title), ("", gap), ("class:muted", hint)])
        ]
        for row in self.rows():
            lines += self._row_lines(row, width)
        chosen = next((i for i, (key, _) in enumerate(lines) if key == self.selected), 0)
        shown = max(4, height)
        start = min(max(0, chosen - shown // 2), max(0, len(lines) - shown))
        out: StyleAndTextTuples = []
        for number, (_, fragments) in enumerate(lines[start : start + shown]):
            if number:
                out.append(("", "\n"))
            out += fragments
        return out

    def _row_lines(self, row: Row, width: int) -> List[Tuple[str, StyleAndTextTuples]]:
        indent = "  " * row.depth
        seconds = duration(row.seconds) if row.seconds >= 0 else ""
        room = max(1, width - cell_len(seconds) - 2)
        left = clip(f"{indent}{row.text}", room)
        click = self._on_click(lambda key=row.key: self.click(key)) if row.key else None
        # The chosen row is reversed, so that it shows without colors too.
        style = f"{row.style} reverse" if row.key and row.key == self.selected else row.style
        line: StyleAndTextTuples = [(style, left, click)]
        if seconds:
            pad_to = max(1, width - cell_len(left) - cell_len(seconds))
            line += [("", " " * pad_to, click), ("class:muted", seconds, click)]
        lines = [(row.key, line)]
        if row.full and row.key in self.expanded:
            for part in textwrap.wrap(row.full, max(10, width - len(indent) - 4)):
                lines.append((row.key, [("class:muted", f"{indent}    {part}")]))
        for output in row.lines:
            text = clip(output, max(1, width - len(indent) - 6))
            lines.append((row.key, [("class:faint", f"{indent}    │ "), ("class:muted", text)]))
        return lines

    @staticmethod
    def _on_click(action: Callable[[], None]):
        def handle(event: MouseEvent):
            if event.event_type == MouseEventType.MOUSE_UP and event.button == MouseButton.LEFT:
                action()
            return None

        return handle
