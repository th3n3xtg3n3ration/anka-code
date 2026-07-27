"""
Anka Tool Subsystem - Model Context Protocol (MCP) Gateway
"""

import logging
from typing import Any, Dict, List, Optional

from anka.tools.base import BaseTool, ToolResult
from anka.tools.sandbox import SecurityPolicyEngine, ToolSandbox

logger = logging.getLogger("anka.tools.mcp_gateway")


class MCPGateway:
    """Gateway for discovering, registering, and invoking Model Context Protocol (MCP) servers."""

    def __init__(
        self,
        policy_engine: Optional[SecurityPolicyEngine] = None,
    ) -> None:
        self._registered_tools: Dict[str, BaseTool] = {}
        self._sandbox = ToolSandbox(policy_engine or SecurityPolicyEngine())

    def register_tool(self, tool: BaseTool) -> None:
        self._registered_tools[tool.name] = tool
        logger.info("MCP Gateway registered tool '%s'", tool.name)

    def list_tools(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "inputSchema": t.schema(),
            }
            for t in self._registered_tools.values()
        ]

    async def invoke_tool(self, tool_name: str, arguments: Dict[str, Any]) -> ToolResult:
        tool = self._registered_tools.get(tool_name)
        if not tool:
            logger.error("MCP tool '%s' not found", tool_name)
            return ToolResult(success=False, output="", error=f"Tool '{tool_name}' not registered")

        try:
            result = await self._sandbox.execute_sandboxed(tool, arguments)
            return result
        except Exception as e:
            logger.error("Error executing MCP tool '%s': %s", tool_name, e)
            return ToolResult(success=False, output="", error=str(e))
