"""
Anka Tool Subsystem - Sandbox Isolation & Security Policy Engine
"""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from anka.tools.base import BaseTool, ToolResult

logger = logging.getLogger("anka.tools.sandbox")


class SecurityPolicyEngine:
    """Evaluates security rules before executing tool actions."""

    def __init__(
        self,
        allow_terminal: bool = False,
        allow_python_exec: bool = False,
        allow_git_write: bool = False,
        allowed_paths: Optional[List[Union[str, Path]]] = None,
    ) -> None:
        self.allow_terminal = allow_terminal
        self.allow_python_exec = allow_python_exec
        self.allow_git_write = allow_git_write
        configured_paths = allowed_paths or [Path.cwd()]
        self.allowed_paths = [
            Path(path).expanduser().resolve(strict=False)
            for path in configured_paths
        ]

    def evaluate(self, tool_name: str, arguments: Dict[str, Any]) -> Tuple[bool, str]:
        if tool_name == "terminal" and not self.allow_terminal:
            return False, "Terminal execution is disabled by policy"
        if tool_name == "python_exec" and not self.allow_python_exec:
            return False, "Python execution is disabled by policy"
        if (
            tool_name == "git"
            and arguments.get("subcommand") == "commit"
            and not self.allow_git_write
        ):
            return False, "Git write operations are disabled by policy"

        if tool_name == "filesystem" and "path" in arguments:
            raw_path = arguments["path"]
            if not isinstance(raw_path, str) or not raw_path.strip():
                return False, "A non-empty filesystem path is required"
            path = Path(raw_path).expanduser().resolve(strict=False)
            allowed = False
            for allowed_root in self.allowed_paths:
                try:
                    path.relative_to(allowed_root)
                    allowed = True
                    break
                except ValueError:
                    continue
            if not allowed:
                return False, f"Path '{raw_path}' is restricted by security policy"

        return True, "Allowed"


class ToolSandbox:
    """Isolated execution wrapper for tool invocation."""

    def __init__(self, policy_engine: Optional[SecurityPolicyEngine] = None) -> None:
        self.policy_engine = policy_engine or SecurityPolicyEngine()

    async def execute_sandboxed(self, tool: BaseTool, arguments: Dict[str, Any]) -> ToolResult:
        allowed, reason = self.policy_engine.evaluate(tool.name, arguments)
        if not allowed:
            logger.warning("Sandbox blocked tool '%s': %s", tool.name, reason)
            return ToolResult(success=False, output="", error=f"Security Policy Block: {reason}")

        logger.debug("Sandbox executing tool '%s'", tool.name)
        return await tool.execute(**arguments)
