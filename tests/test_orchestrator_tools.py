"""
Unit Tests for Anka Multi-Agent Orchestrator & Tool Sandbox (Phase 4)
"""

import pytest
import os
from anka.orchestrator import (
    AgentCard,
    AgentRegistry,
    Bid,
    VCGAuctionManager,
    WorkflowDAG,
    CircuitBreaker,
)
from anka.tools import (
    MCPGateway,
    SecurityPolicyEngine,
    ToolSandbox,
    TerminalTool,
    FilesystemTool,
    PythonExecTool,
)


@pytest.mark.asyncio
async def test_vcg_auction_manager():
    auction = VCGAuctionManager()

    bid1 = Bid(agent_id="agent-coder-1", capabilities_offered={"python", "git"}, bid_value=8.0, estimated_cost=0.05)
    bid2 = Bid(agent_id="agent-coder-2", capabilities_offered={"python"}, bid_value=5.0, estimated_cost=0.02)
    bid3 = Bid(agent_id="agent-tester-1", capabilities_offered={"pytest"}, bid_value=6.0, estimated_cost=0.03)

    result = auction.assemble_team(
        required_capabilities={"python", "pytest"}, candidate_bids=[bid1, bid2, bid3]
    )

    assert "agent-coder-1" in result.winning_team or "agent-coder-2" in result.winning_team
    assert "agent-tester-1" in result.winning_team
    assert result.total_value > 0.0


@pytest.mark.asyncio
async def test_workflow_dag():
    dag = WorkflowDAG(workflow_id="wf-1")
    t1 = dag.add_task("t1", task_type="plan", description="Plan architecture")
    t2 = dag.add_task("t2", task_type="code", description="Implement code", dependencies={"t1"})

    ready = dag.get_executable_tasks()
    assert len(ready) == 1
    assert ready[0].task_id == "t1"

    dag.mark_completed("t1", result="Plan complete")
    
    ready_after = dag.get_executable_tasks()
    assert len(ready_after) == 1
    assert ready_after[0].task_id == "t2"


@pytest.mark.asyncio
async def test_mcp_gateway_and_sandbox():
    gateway = MCPGateway(
        policy_engine=SecurityPolicyEngine(allow_python_exec=True)
    )
    fs_tool = FilesystemTool()
    py_tool = PythonExecTool(allow_execution=True)

    gateway.register_tool(fs_tool)
    gateway.register_tool(py_tool)

    tools_list = gateway.list_tools()
    assert len(tools_list) == 2

    # Execute python code via gateway
    res = await gateway.invoke_tool("python_exec", {"code": "print('Anka AIOS')"})
    assert res.success
    assert "Anka AIOS" in res.output

    # Test Sandbox Security Policy
    sandbox = ToolSandbox()
    res_fs = await sandbox.execute_sandboxed(fs_tool, {"action": "write", "path": "./temp_test.txt", "content": "hello"})
    assert res_fs.success

    if os.path.exists("./temp_test.txt"):
        os.remove("./temp_test.txt")


@pytest.mark.asyncio
async def test_filesystem_tool_rejects_workspace_escape(tmp_path):
    fs_tool = FilesystemTool(root_path=tmp_path)
    result = await fs_tool.execute(
        action="write",
        path="../outside.txt",
        content="must not escape",
    )

    assert result.success is False
    assert "escapes the workspace root" in result.error
    assert not (tmp_path.parent / "outside.txt").exists()
