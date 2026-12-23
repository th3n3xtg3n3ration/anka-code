"""
Unified UX Renderer Orchestrator for Anka CLI
"""

from __future__ import annotations

from typing import Awaitable, Callable, Optional

from rich.console import Console

from anka.cli.ui.activity import ActivityManager
from anka.cli.ui.approval import ApprovalManager, Chooser
from anka.cli.ui.explain import ExplainRenderer
from anka.cli.ui.plan import PlanRenderer
from anka.cli.ui.result import ResultRenderer
from anka.cli.ui.run import RunGuidanceRenderer


class UXRenderer:
    """Bundle the renderers one task needs."""

    def __init__(
        self,
        console: Optional[Console] = None,
        input_reader: Optional[Callable[[str], Awaitable[str]]] = None,
        chooser: Optional[Chooser] = None,
    ) -> None:
        self.console = console or Console()
        self.activity = ActivityManager(self.console)
        self.plan = PlanRenderer(self.console)
        self.explain = ExplainRenderer(self.console)
        self.approval = ApprovalManager(self.console, input_reader=input_reader, chooser=chooser)
        self.result = ResultRenderer(self.console)
        self.run = RunGuidanceRenderer(self.console)
