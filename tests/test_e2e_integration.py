"""
End-to-End Integration Test Suite for Complete Anka AIOS 8-Subsystem Engine
"""

import pytest
import asyncio
from anka.kernel import ProcessManager, MLFQScheduler, BudgetTreeManager, KernelEventBus, Budget
from anka.models import LinUCBRouter, AnthropicAdapter, DeepSeekAdapter, OllamaAdapter
from anka.memory import MemoryController, MemoryTier
from anka.orchestrator import VCGAuctionManager, Bid, AgentCard, AgentRegistry, WorkflowDAG
from anka.compiler import PromptCompiler, MetaToolAggregator
from anka.tools import (
    MCPGateway,
    ToolSandbox,
    PythonExecTool,
    FilesystemTool,
    SecurityPolicyEngine,
)
from anka.evolution import SEATEngine
from anka.observability import PrometheusMetricsCollector, OpenTelemetryTracer
from anka.api import AnkaAPIServer


@pytest.mark.asyncio
async def test_full_anka_aios_e2e_execution():
    """Simulate complete autonomous SE workflow across all 8 Anka subsystems."""
    print("\n[E2E] 1. Initializing AI Kernel & Event Bus...")
    pm = ProcessManager()
    btm = BudgetTreeManager()
    scheduler = MLFQScheduler(pm)
    bus = KernelEventBus()
    
    # Root Planner Process
    root_budget = Budget(max_tokens=50000, max_cost_usd=2.0)
    root_proc = await pm.create_process(
        "planner",
        ppid=0,
        metadata={"budget": root_budget},
    )
    btm.register_budget(root_proc.pid, ppid=0, budget=root_budget)
    await scheduler.enqueue(root_proc.pid)

    print("[E2E] 2. Initializing Model Router (LinUCB Contextual Bandit)...")
    router = LinUCBRouter(feature_dim=6)
    router.register_adapter("claude", AnthropicAdapter("claude-3-5-sonnet"))
    router.register_adapter("deepseek", DeepSeekAdapter("deepseek-v3"))
    router.register_adapter("ollama", OllamaAdapter("llama3.3:70b"))

    features = router.extract_features(task_complexity=0.8, context_length=5000, remaining_budget_usd=2.0)
    selected_model = router.select_model(features, remaining_budget_usd=2.0)
    assert selected_model in ("claude", "deepseek", "ollama")

    print("[E2E] 3. Initializing Stratified Hybrid Memory & Delta-CRDT...")
    mem_ctrl = MemoryController(agent_id=f"agent-{root_proc.pid}")
    item = mem_ctrl.store_memory(content="def fix_bug(): return True", tier=MemoryTier.L1_WORKING)
    assert item.item_id is not None

    print("[E2E] 4. Executing VCG Team Auction & Workflow DAG...")
    registry = AgentRegistry()
    registry.register_agent(AgentCard("agent-coder-1", "coder", {"python", "git"}, performance_score=0.95))
    registry.register_agent(AgentCard("agent-tester-1", "tester", {"pytest"}, performance_score=0.90))

    auction = VCGAuctionManager()
    bids = [
        Bid("agent-coder-1", {"python", "git"}, bid_value=8.0, estimated_cost=0.05),
        Bid("agent-tester-1", {"pytest"}, bid_value=6.0, estimated_cost=0.03),
    ]
    auction_res = auction.assemble_team({"python", "pytest"}, bids)
    assert len(auction_res.winning_team) == 2

    dag = WorkflowDAG(workflow_id="wf-e2e")
    t1 = dag.add_task("t1", task_type="code", description="Write function", capabilities={"python"})
    t2 = dag.add_task("t2", task_type="test", description="Run tests", capabilities={"pytest"}, dependencies={"t1"})
    
    dag.mark_completed("t1", "def solve(): return 42")
    dag.mark_completed("t2", "Tests passed 100%")
    assert dag.is_finished()

    print("[E2E] 5. Tool Sandbox & MCP Gateway Execution...")
    gateway = MCPGateway(
        policy_engine=SecurityPolicyEngine(allow_python_exec=True)
    )
    py_tool = PythonExecTool(allow_execution=True)
    gateway.register_tool(py_tool)

    res = await gateway.invoke_tool("python_exec", {"code": "x = 21 * 2; print(x)"})
    assert res.success
    assert "42" in res.output

    print("[E2E] 6. SEAT Topology Evolution Engine...")
    seat = SEATEngine()
    dag_faulty = WorkflowDAG(workflow_id="wf-faulty")
    f1 = dag_faulty.add_task("f1", task_type="code", description="Faulty task")
    seat.mutate_on_failure(dag_faulty, "f1", "AssertionError")
    assert "debug-f1" in dag_faulty._nodes

    print("[E2E] 7. Observability Metrics & Tracing Exporter...")
    metrics = PrometheusMetricsCollector()
    metrics.record_task_submitted()
    metrics.record_task_completed(tokens=150, cost_usd=0.005, model_name=selected_model)
    prom_text = metrics.export_prometheus_text()
    assert "anka_tasks_completed_total 1" in prom_text

    tracer = OpenTelemetryTracer()
    span = tracer.start_span("e2e_workflow")
    tracer.end_span(span.span_id, attributes={"status": "success"})
    assert len(tracer.list_completed_spans()) == 1

    print("[E2E] 8. API Server Integration Test...")
    api = AnkaAPIServer()
    status = api.get_status()
    assert "default_model" in status

    print("\n[E2E] FULL ANKA AIOS 8-SUBSYSTEM ENGINE INTEGRATION SUCCESSFUL! 🚀")
