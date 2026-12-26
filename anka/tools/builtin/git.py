# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka Builtin Tool - Git Version Control Operations
"""

from __future__ import annotations

import asyncio
import re
import shlex
from pathlib import Path
from typing import Any, Dict, List

from anka.execution.process import GIT
from anka.tools.base import BaseTool, ToolResult

# Options such as --output, --ext-diff, and --no-index would let a "read" write
# files, run programs, or leave the repository, so only known-safe ones pass.
SAFE_READ_OPTION = re.compile(
    r"-\d+|-n\d*|-p|-s|--short|--porcelain|--branch|--stat|--oneline|--cached|--staged"
    r"|--name-only|--name-status|--no-color|--graph|--all|--max-count=\d+"
    r"|--since=[\w .:-]+|--until=[\w .:-]+|--author=[\w .@-]+"
)


class GitTool(BaseTool):
    """Executes Git repository operations (status, diff, commit, log)."""

    def __init__(
        self,
        root_path: Path | None = None,
        allow_write: bool = False,
    ) -> None:
        super().__init__(
            name="git",
            description="Executes Git commands (status, diff, log, commit).",
        )
        self.root_path = (root_path or Path.cwd()).resolve()
        self.allow_write = allow_write

    def schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "subcommand": {"type": "string", "enum": ["status", "diff", "log", "commit"]},
                "args": {"type": "string", "description": "Additional git command arguments."},
            },
            "required": ["subcommand"],
        }

    async def execute(self, **kwargs: Any) -> ToolResult:
        subcommand = kwargs.get("subcommand", "status")
        args = kwargs.get("args", "")
        if subcommand not in {"status", "diff", "log", "commit"}:
            return ToolResult(success=False, output="", error="Unsupported git subcommand")
        if subcommand == "commit" and not self.allow_write:
            return ToolResult(
                success=False,
                output="",
                error="Git commit requires explicit tool authorization",
            )
        try:
            parsed_args = shlex.split(args)
        except ValueError as exc:
            return ToolResult(success=False, output="", error=f"Invalid git arguments: {exc}")

        return await self.run(subcommand, parsed_args)

    async def run(self, subcommand: str, parsed_args: List[str]) -> ToolResult:
        """Run a subcommand with already separated arguments."""
        if subcommand != "commit":
            unsafe = [
                arg
                for arg in parsed_args
                if arg.startswith("-") and arg != "--" and not SAFE_READ_OPTION.fullmatch(arg)
            ]
            if unsafe:
                return ToolResult(
                    success=False, output="", error=f"Unsupported git option: {unsafe[0]}"
                )

        try:
            proc = await asyncio.create_subprocess_exec(
                *(GIT if subcommand != "commit" else GIT[:1]),
                "--no-pager",
                subcommand,
                *(("--no-ext-diff", "--no-textconv") if subcommand in {"diff", "log"} else ()),
                *parsed_args,
                cwd=str(self.root_path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            out_str = stdout.decode("utf-8", errors="replace")
            err_str = stderr.decode("utf-8", errors="replace")

            if proc.returncode == 0:
                return ToolResult(success=True, output=out_str)
            return ToolResult(success=False, output=out_str, error=err_str)
        except Exception as e:
            return ToolResult(success=False, output="", error=str(e))
