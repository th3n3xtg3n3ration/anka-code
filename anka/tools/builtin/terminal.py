"""
Anka Builtin Tool - Shell Terminal Execution
"""

from __future__ import annotations

import asyncio
import os
import signal
import time
from pathlib import Path
from typing import Any, Dict

from anka.tools.base import BaseTool, ToolResult


class TerminalTool(BaseTool):
    """Executes shell commands in a subprocess."""

    def __init__(
        self,
        root_path: Path | None = None,
        allow_execution: bool = False,
        timeout_seconds: float = 60.0,
    ) -> None:
        super().__init__(
            name="terminal",
            description="Executes shell commands in the operating system environment.",
        )
        self.root_path = (root_path or Path.cwd()).resolve()
        self.allow_execution = allow_execution
        self.timeout_seconds = timeout_seconds

    def schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The exact shell command line string to execute.",
                }
            },
            "required": ["command"],
        }

    async def execute(self, **kwargs: Any) -> ToolResult:
        command = kwargs.get("command", "")
        if not command:
            return ToolResult(success=False, output="", error="No command provided")
        if not self.allow_execution:
            return ToolResult(
                success=False,
                output="",
                error="Terminal execution requires explicit tool authorization",
            )

        t0 = time.time()
        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                cwd=str(self.root_path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=self.timeout_seconds,
                )
            except asyncio.TimeoutError:
                # The shell's children hold the pipes open, so stop the whole group.
                os.killpg(proc.pid, signal.SIGKILL)
                await proc.communicate()
                return ToolResult(
                    success=False,
                    output="",
                    error=f"Terminal command exceeded {self.timeout_seconds:.1f}s timeout",
                    execution_time_ms=(time.time() - t0) * 1000.0,
                )
            dt = (time.time() - t0) * 1000.0

            out_str = stdout.decode("utf-8", errors="replace")
            err_str = stderr.decode("utf-8", errors="replace")

            if proc.returncode == 0:
                return ToolResult(success=True, output=out_str, execution_time_ms=dt)
            else:
                return ToolResult(
                    success=False, output=out_str, error=err_str, execution_time_ms=dt
                )

        except Exception as e:
            return ToolResult(
                success=False,
                output="",
                error=str(e),
                execution_time_ms=(time.time() - t0) * 1000.0,
            )
