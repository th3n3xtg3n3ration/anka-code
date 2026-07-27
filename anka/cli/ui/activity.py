"""
Ephemeral Activity Manager for Anka AIOS CLI
"""

from __future__ import annotations

from typing import Optional

from rich.console import Console
from rich.markup import escape
from rich.status import Status


class ActivityManager:
    """Manages single ephemeral activity status indicators that disappear on completion."""

    def __init__(self, console: Optional[Console] = None) -> None:
        self.console = console or Console()
        self._status: Optional[Status] = None

    def start(self, message: str) -> None:
        """Start an ephemeral activity status spinner."""
        self.stop()
        self._status = Status(
            f"[dim]{escape(message)}[/dim]",
            console=self.console,
            spinner="dots",
        )
        self._status.start()

    def update(self, message: str) -> None:
        """Update active ephemeral message."""
        if self._status:
            self._status.update(f"[dim]{escape(message)}[/dim]")
        else:
            self.start(message)

    def finish(self) -> None:
        """Stop activity status and clear line completely."""
        self.stop()

    def stop(self) -> None:
        """Stop active status spinner."""
        if self._status:
            try:
                self._status.stop()
            except Exception:
                pass
            self._status = None
