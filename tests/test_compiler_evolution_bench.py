"""
Unit Tests for Phase 5: Compiler, SEAT Evolution & SWE-bench Subsystems
"""

import pytest
from anka.compiler import PromptCompiler, MetaToolAggregator
from anka.evolution import SEATEngine, Experience, PrioritizedExperienceReplay
from anka.orchestrator import WorkflowDAG
from anka.benchmarks import BenchmarkTask, SWEBenchRunner, CostBenchmarkRunner
from anka.tools.builtin import FilesystemTool, PythonExecTool


@pytest.mark.asyncio
async def test_prompt_compiler():
    compiler = PromptCompiler()
    compiled = compiler.compile_template(
        template_name="code_review",
        base_prompt="Review python code for security bugs.",
        constraints=["Output JSON only", "Max 100 tokens"],
        few_shot_examples=[{"input": "def foo(): pass", "output": "{'bugs': []}"}],
    )
    assert "CONSTRAINTS:" in compiled
    assert "FEW-SHOT EXAMPLES:" in compiled


@pytest.mark.asyncio
async def test_meta_tool_aggregator():
    aggregator = MetaToolAggregator()
    fs = FilesystemTool()
    py = PythonExecTool()

    sequence = [(fs, {"action": "write", "path": "temp.py", "content": "print(123)"}), (py, {"code": "print('done')"})]
    meta_tool = aggregator.extract_meta_tool("write_and_run", sequence)
    
    assert meta_tool.name == "write_and_run"


@pytest.mark.asyncio
async def test_seat_evolution_engine():
    seat = SEATEngine()
    dag = WorkflowDAG(workflow_id="wf-test")
    t1 = dag.add_task("t1", task_type="code", description="Write code")

    # Simulate failure -> SEAT injects debug node
    mutated = seat.mutate_on_failure(dag, failed_task_id="t1", error_trace="SyntaxError: invalid syntax")
    assert mutated
    assert "debug-t1" in dag._nodes


@pytest.mark.asyncio
async def test_experience_replay():
    buffer = PrioritizedExperienceReplay(capacity=100)
    exp = Experience(
        experience_id="exp-1",
        state={"task": "code"},
        action={"model": "claude"},
        reward=1.0,
        next_state={"done": True},
        td_error=0.5,
    )
    buffer.add(exp)
    assert buffer.size() == 1

    samples, weights = buffer.sample(batch_size=1)
    assert len(samples) == 1
    assert samples[0].experience_id == "exp-1"


@pytest.mark.asyncio
async def test_swe_bench_runner():
    runner = SWEBenchRunner()
    task = BenchmarkTask(
        task_id="django-101",
        repo="django/django",
        problem_statement="Fix bug",
        patch_gold="def fix(): pass",
        test_patch="test_fix()",
    )

    success = runner.evaluate_task(task, agent_patch="def fix(): pass", cost_usd=0.05, latency_s=2.5, tokens=1000)
    assert success

    metrics = runner.compute_summary_metrics()
    assert metrics.total_tasks == 1
    assert metrics.resolved_tasks == 1
    assert metrics.pass_at_1_rate == 1.0
