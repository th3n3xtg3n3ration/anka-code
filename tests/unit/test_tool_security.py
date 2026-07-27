"""Default-deny tests for executable tools."""

import pytest

from anka.tools import MCPGateway, PythonExecTool, TerminalTool


@pytest.mark.asyncio
async def test_mcp_gateway_denies_python_execution_by_default():
    gateway = MCPGateway()
    gateway.register_tool(PythonExecTool(allow_execution=True))

    result = await gateway.invoke_tool("python_exec", {"code": "print('unsafe')"})

    assert result.success is False
    assert "disabled by policy" in result.error


@pytest.mark.asyncio
async def test_python_tool_requires_explicit_authorization():
    result = await PythonExecTool().execute(code="print('unsafe')")

    assert result.success is False
    assert "explicit tool authorization" in result.error


@pytest.mark.asyncio
async def test_terminal_tool_requires_explicit_authorization():
    result = await TerminalTool().execute(command="echo unsafe")

    assert result.success is False
    assert "explicit tool authorization" in result.error
