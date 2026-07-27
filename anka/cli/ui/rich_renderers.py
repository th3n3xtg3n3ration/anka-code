"""
Rich UI Renderers & Visual Components for Anka AIOS Console (Dynamic Model Consistency)
"""

import time
from typing import List, Dict, Any, Optional
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.tree import Tree
from rich.text import Text
from rich.progress import Progress, BarColumn, TextColumn, SpinnerColumn
from anka.cli.themes.palettes import ThemeEngine, CYBER_THEME
from anka.cli.context.detector import WorkspaceContext


class RichUIRenderer:
    """Renders cyber-themed Rich panels, AIOS console status bars, execution timelines, and plans."""

    def __init__(self, console: Optional[Console] = None, theme_engine: Optional[ThemeEngine] = None) -> None:
        self.console = console or Console()
        self.theme_engine = theme_engine or ThemeEngine()

    def render_console_status_bar(
        self,
        ctx: WorkspaceContext,
        session_id: str,
        model_name: str,
        budget_remaining: float,
        active_procs: int,
        active_agents: int,
        tool_count: int,
        memory_mb: float = 318.0,
        approval_mode: str = "Safe",
    ) -> None:
        """Render single-line borderless header dynamically matching active model."""
        display_model = model_name
        if model_name == "openrouter/auto":
            display_model = "OpenRouter (Auto)"
        elif model_name == "claude-3-5-sonnet":
            display_model = "Claude 3.5 Sonnet"
        elif model_name == "gpt-4o":
            display_model = "GPT-4o"

        header = Text()
        header.append("Anka ", style="bold cyan")
        header.append("• ", style="dim white")
        header.append(f"{ctx.git_branch} ", style="bold white")
        header.append("• ", style="dim white")
        header.append(f"{display_model} ", style="bold white")
        header.append("• ", style="dim white")
        header.append("Ready", style="bold green")

        self.console.print()
        self.console.print(header)
        self.console.print()

    def render_execution_timeline(self, stages: Dict[str, float]) -> None:
        """Render live execution stage indicators."""
        p = self.theme_engine.palette
        self.console.print(f"\n[bold {p.primary}]◆ Execution Stage:[/bold {p.primary}]")

    def render_event_log(self, events: List[Dict[str, str]]) -> None:
        """Render event journal table."""
        table = Table(title="📜 AIOS Event Journal", expand=True)
        table.add_column("Time", style="cyan", width=12)
        table.add_column("Event / Signal", style="bold white")
        for e in events:
            table.add_row(e["time"], e["event"])
        self.console.print(table)

    def render_process_monitor_table(self, processes: List[Dict[str, Any]]) -> None:
        """Render process monitor table."""
        table = Table(title="⚡ AIOS Kernel Process Table", expand=True)
        table.add_column("PID", style="cyan", width=6)
        table.add_column("PPID", style="dim cyan", width=6)
        table.add_column("Agent Type", style="magenta", width=15)
        table.add_column("State", style="bold green", width=12)
        table.add_column("Task Description", style="white")

        for proc in processes:
            table.add_row(
                str(proc["pid"]),
                str(proc["ppid"]),
                proc["agent_type"],
                proc["state"],
                proc["task"],
            )
        self.console.print(table)
