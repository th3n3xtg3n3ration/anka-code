"""
Anka Builtin Tool - In-Memory Python Code Execution
"""

import asyncio
import os
import sys
import tempfile
from typing import Any, Dict

from anka.tools.base import BaseTool, ToolResult


class PythonExecTool(BaseTool):
    """Executes Python code snippets in an isolated runtime environment."""

    def __init__(
        self,
        allow_execution: bool = False,
        timeout_seconds: float = 10.0,
    ) -> None:
        super().__init__(
            name="python_exec",
            description="Executes explicitly approved Python code in a short-lived subprocess.",
        )
        self.allow_execution = allow_execution
        self.timeout_seconds = timeout_seconds

    def schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Python source code string to execute."}
            },
            "required": ["code"],
        }

    async def execute(self, **kwargs: Any) -> ToolResult:
        code = kwargs.get("code", "")
        if not code:
            return ToolResult(success=False, output="", error="No Python code provided")
        if not self.allow_execution:
            return ToolResult(
                success=False,
                output="",
                error="Python execution requires explicit tool authorization",
            )

        with tempfile.TemporaryDirectory(prefix="anka-python-") as temp_dir:
            try:
                process = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-I",
                    "-S",
                    "-c",
                    code,
                    cwd=temp_dir,
                    env={
                        "PATH": os.environ.get("PATH", ""),
                        "PYTHONIOENCODING": "utf-8",
                    },
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=self.timeout_seconds,
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.communicate()
                return ToolResult(
                    success=False,
                    output="",
                    error=f"Python execution exceeded {self.timeout_seconds:.1f}s timeout",
                )

        output = stdout.decode("utf-8", errors="replace")
        error = stderr.decode("utf-8", errors="replace")
        return ToolResult(
            success=process.returncode == 0,
            output=output,
            error=error or None,
        )
