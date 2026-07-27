"""
Unit Tests for Anka AI Kernel Subsystem
"""

import asyncio
import pytest
from anka.kernel import (
    AgentProcess,
    ProcessState,
    ProcessManager,
    Budget,
    BudgetTreeManager,
    MLFQScheduler,
    KernelEventBus,
    CheckpointManager,
)
from anka.protocols import (
    AnkaMessage,
    MessageRole,
    MessageType,
    Event,
    EventTopic,
    AgentToAgentProtocol,
)


@pytest.mark.asyncio
async def test_process_lifecycle():
    pm = ProcessManager()
    proc1 = await pm.create_process(agent_type="planner", ppid=0)
    assert proc1.pid == 1
    assert proc1.state == ProcessState.CREATED

    await pm.transition_state(proc1.pid, ProcessState.INITIALIZING)
    await pm.transition_state(proc1.pid, ProcessState.READY)
    await pm.transition_state(proc1.pid, ProcessState.RUNNING)
    assert proc1.state == ProcessState.RUNNING

    proc2 = await pm.create_process(agent_type="coder", ppid=proc1.pid)
    assert proc2.pid == 2
    assert proc2.ppid == 1
    assert proc2.pid in proc1.children


@pytest.mark.asyncio
async def test_budget_conservation_tree():
    btm = BudgetTreeManager()
    parent_budget = Budget(max_tokens=10000, max_cost_usd=2.0)
    assert btm.register_budget(pid=1, ppid=0, budget=parent_budget)

    # Valid child request
    child1_budget = Budget(max_tokens=5000, max_cost_usd=1.0)
    assert btm.register_budget(pid=2, ppid=1, budget=child1_budget)

    # Invalid sibling request (aggregate child reservation exceeds parent).
    child2_budget = Budget(max_tokens=5001, max_cost_usd=1.01)
    assert not btm.register_budget(pid=3, ppid=1, budget=child2_budget)

    # Record usage and verify propagation
    assert btm.record_usage(pid=2, tokens=1000, cost=0.5)
    assert parent_budget.tokens_used == 1000
    assert parent_budget.cost_used == 0.5

    # Usage beyond any budget in the lineage is rejected without mutation.
    previous_parent_tokens = parent_budget.tokens_used
    assert not btm.record_usage(pid=2, tokens=5000, cost=0.6)
    assert parent_budget.tokens_used == previous_parent_tokens


@pytest.mark.asyncio
async def test_mlfq_scheduler():
    pm = ProcessManager()
    scheduler = MLFQScheduler(process_mgr=pm)

    proc1 = await pm.create_process(agent_type="planner", priority=0)
    proc2 = await pm.create_process(agent_type="coder", priority=1)

    await scheduler.enqueue(proc1.pid)
    await scheduler.enqueue(proc2.pid)

    scheduled_pid = await scheduler.schedule_next()
    assert scheduled_pid == proc1.pid

    # Yield control
    await scheduler.yield_control(pid=proc1.pid, steps_done=1)


@pytest.mark.asyncio
async def test_event_bus():
    bus = KernelEventBus()
    received_events = []

    def handler(evt: Event):
        received_events.append(evt)

    bus.subscribe(EventTopic.PROCESS_CREATED, handler)
    evt = Event(topic=EventTopic.PROCESS_CREATED, sender_pid=1, payload={"name": "test"})
    await bus.publish(evt)

    assert len(received_events) == 1
    assert received_events[0].event_id == evt.event_id


@pytest.mark.asyncio
async def test_a2a_protocol():
    a2a = AgentToAgentProtocol()
    received = []

    def agent_callback(msg: AnkaMessage):
        received.append(msg)

    a2a.register_agent(pid=2, callback=agent_callback)

    msg = AnkaMessage(
        sender_pid=1,
        receiver_pid=2,
        role=MessageRole.AGENT,
        msg_type=MessageType.TASK_REQUEST,
        content="Execute task A",
    )
    success = await a2a.send_message(msg)
    assert success
    assert len(received) == 1
    assert received[0].content == "Execute task A"
