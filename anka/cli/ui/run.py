"""
Run Guidance & Open URL Renderer for Anka AIOS CLI
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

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
        commands: List[str] = []
        open_url: Optional[str] = None
        if (target_dir_abs / "server.py").exists():
            if str(target_dir_rel) != ".":
                commands.append(f"cd {target_dir_rel}")
            commands.append("python3 server.py")
            open_url = "http://localhost:8080"
        elif (target_dir_abs / "main.py").exists():
            if str(target_dir_rel) != ".":
                commands.append(f"cd {target_dir_rel}")
            commands.append("python3 main.py")
        elif html_file.exists():
            open_url = "http://localhost:8080"
        else:
            python_files = [
                Path(file_info["path"])
                for file_info in written_files
                if Path(file_info["path"]).suffix == ".py"
                and "tests" not in Path(file_info["path"]).parts
            ]
            if len(python_files) == 1:
                commands.append(f"python3 {python_files[0].as_posix()}")

        if commands:
            self.console.print("\n[bold cyan]Next step[/bold cyan]")
            for command in commands:
                self.console.print(f"  [bold white]{command}[/bold white]")
        if open_url:
            self.console.print("\n[bold cyan]Open[/bold cyan]")
            self.console.print(f"  [cyan]{open_url}[/cyan]")
        if commands or open_url:
            self.console.print()
