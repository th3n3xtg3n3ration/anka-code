"""
Anka Compiler Subsystem - Meta-Tool Aggregator
"""

import logging
from typing import Any, Dict, List, Tuple
from anka.tools.base import BaseTool, ToolResult

logger = logging.getLogger("anka.compiler.meta_tools")


class CompositeMetaTool(BaseTool):
    """A meta-tool that executes a sequence of underlying tool calls in a single step."""

    def __init__(self, name: str, description: str, tool_sequence: List[Tuple[BaseTool, Dict[str, Any]]]) -> None:
        super().__init__(name=name, description=description)
        self.tool_sequence = tool_sequence

    def schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {"meta_task": {"type": "string", "description": "Execute composite meta-tool"}},
        }

    async def execute(self, **kwargs: Any) -> ToolResult:
        outputs = []
        for tool, fixed_args in self.tool_sequence:
            res = await tool.execute(**fixed_args)
            if not res.success:
                return ToolResult(
                    success=False,
                    output="\n".join(outputs),
                    error=f"Meta-tool step failed at '{tool.name}': {res.error}",
                )
            outputs.append(f"[{tool.name}]: {res.output}")

        return ToolResult(success=True, output="\n".join(outputs))


class MetaToolAggregator:
    """Detects recurring tool sequences and aggregates them into deterministic meta-tools."""

    def __init__(self) -> None:
        self._execution_history: List[List[str]] = []

    def record_sequence(self, sequence: List[str]) -> None:
        self._execution_history.append(sequence)

    def extract_meta_tool(
        self, meta_name: str, tool_sequence: List[Tuple[BaseTool, Dict[str, Any]]]
    ) -> CompositeMetaTool:
        desc = f"Composite meta-tool aggregating: {[t[0].name for t in tool_sequence]}"
        meta_tool = CompositeMetaTool(name=meta_name, description=desc, tool_sequence=tool_sequence)
        logger.info("Extracted composite meta-tool '%s'", meta_name)
        return meta_tool
