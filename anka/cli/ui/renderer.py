"""
Unified UX Renderer Orchestrator for Anka AIOS CLI
"""

from __future__ import annotations

from typing import Awaitable, Callable, Optional

from rich.console import Console

from anka.cli.ui.activity import ActivityManager
from anka.cli.ui.approval import ApprovalManager
from anka.cli.ui.explain import ExplainRenderer
from anka.cli.ui.plan import PlanRenderer
from anka.cli.ui.result import ResultRenderer
from anka.cli.ui.run import RunGuidanceRenderer


class UXRenderer:
    """Unified UX Renderer facilitating borderless, zero-noise Claude Code terminal rendering."""

    def __init__(
        self,
        console: Optional[Console] = None,
        input_reader: Optional[Callable[[str], Awaitable[str]]] = None,
    ) -> None:
        self.console = console or Console()
        self.activity = ActivityManager(self.console)
        self.plan = PlanRenderer(self.console)
        self.explain = ExplainRenderer(self.console)
        self.approval = ApprovalManager(self.console, input_reader=input_reader)
        self.result = ResultRenderer(self.console)
        self.run = RunGuidanceRenderer(self.console)
