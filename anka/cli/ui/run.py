"""
Run Guidance & Open URL Renderer for Anka AIOS CLI
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Dict, Any, Optional
from rich.console import Console


class RunGuidanceRenderer:
    """Renders borderless Run & Open guidance matching Claude Code UX."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()

    def render_guidance(self, written_files: List[Dict[str, Any]]) -> None:
        """Render run commands and browser URL."""
        if not written_files:
            return

        target_dir_rel = Path(written_files[0]["path"]).parent
        target_dir_abs = Path(written_files[0]["abs_path"]).parent
        html_file = target_dir_abs / "index.html"

        self.console.print("\n[bold cyan]Run[/bold cyan]")
        
        if (target_dir_abs / "server.py").exists():
            self.console.print(f"  [bold white]$ cd {target_dir_rel}[/bold white]")
            self.console.print("  [bold white]$ python3 server.py[/bold white]")
            self.console.print("\n[bold cyan]Open[/bold cyan]")
            self.console.print("  [cyan]http://localhost:8080[/cyan]\n")
        elif (target_dir_abs / "main.py").exists():
            self.console.print(f"  [bold white]$ cd {target_dir_rel}[/bold white]")
            self.console.print("  [bold white]$ python3 main.py[/bold white]\n")
        elif html_file.exists():
            self.console.print("\n[bold cyan]Open[/bold cyan]")
            self.console.print(f"  [cyan]http://localhost:8080[/cyan]\n")
