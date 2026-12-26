# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Ask whether proposed changes may be written."""

from __future__ import annotations

import asyncio
import sys
from typing import Awaitable, Callable, List, Optional, Sequence

from rich.console import Console

from anka.cli.ui.plan import PlanRenderer
from anka.cli.ui.select import Menu, Option
from anka.execution.changes import FileChange

APPLY = Option("apply", "Yes, apply", key="y")
REVIEW = Option("review", "Show the full diff first", key="d")
CANCEL = Option("cancel", "No, change nothing", key="n")

Chooser = Callable[[str, Sequence[Option]], Awaitable[Optional[str]]]


class ApprovalManager:
    """Use a menu in a terminal and a typed answer everywhere else."""

    def __init__(
        self,
        console: Optional[Console] = None,
        input_reader: Optional[Callable[[str], Awaitable[str]]] = None,
        chooser: Optional[Chooser] = None,
    ) -> None:
        self.console = console or Console()
        self.input_reader = input_reader
        self.chooser = chooser
        self.plan = PlanRenderer(self.console)

    async def prompt_approval(
        self,
        changes: List[FileChange],
        approval_mode: str = "Safe",
    ) -> bool:
        """Return True only for an explicit yes."""
        if approval_mode.lower() in ("autonomous", "unrestricted"):
            return True
        count = len(changes)
        title = "Apply this change?" if count == 1 else f"Apply these {count} changes?"
        answer = await self._ask(title, [APPLY, REVIEW, CANCEL])
        if answer == REVIEW.value:
            self.plan.render_plan(changes, preview=True)
            answer = await self._ask(title, [APPLY, CANCEL])
        return answer == APPLY.value

    async def _ask(self, title: str, options: Sequence[Option]) -> Optional[str]:
        if self.chooser is not None:
            return await self.chooser(title, options)
        if self.input_reader is None and sys.stdin.isatty() and self.console.is_terminal:
            menu = Menu(title, options)
            menu.forget_keys()
            return await menu.run_async()
        self.console.print(title)
        for option in options:
            self.console.print(f"  {option.key}  {option.label}", highlight=False)
        keys = "/".join("N" if option is CANCEL else option.key for option in options)
        prompt = f"Choose [{keys}]: "
        if self.input_reader is not None:
            reply = await self.input_reader(prompt)
        else:
            try:
                reply = await asyncio.to_thread(input, prompt)
            except EOFError:  # Nobody is there to answer.
                reply = ""
        reply = reply.strip().lower()
        matches = (option.value for option in options if reply in (option.key, option.value))
        return "apply" if reply == "yes" else next(matches, None)
