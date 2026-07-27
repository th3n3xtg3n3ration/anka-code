"""Security and workspace-boundary tests for built-in tools."""

import pytest

from anka.tools import (
    FilesystemTool,
    MCPGateway,
    PythonExecTool,
    SecurityPolicyEngine,
    TerminalTool,
)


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


@pytest.mark.asyncio
async def test_filesystem_tool_rejects_workspace_escape(tmp_path):
    tool = FilesystemTool(root_path=tmp_path)

    result = await tool.execute(
        action="write",
        path="../outside.txt",
        content="unsafe",
    )

    assert result.success is False
    assert "escapes the workspace root" in result.error
    assert not (tmp_path.parent / "outside.txt").exists()


@pytest.mark.asyncio
async def test_explicit_policy_allows_isolated_python_execution():
    gateway = MCPGateway(policy_engine=SecurityPolicyEngine(allow_python_exec=True))
    gateway.register_tool(PythonExecTool(allow_execution=True))

    result = await gateway.invoke_tool(
        "python_exec",
        {"code": "print(21 * 2)"},
    )

    assert result.success is True
    assert result.output.strip() == "42"
