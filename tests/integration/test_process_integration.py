"""
Integration Tests for Process Tree Concurrency & Lifecycle
"""

import asyncio

import pytest

from anka.kernel.process import ProcessManager, ProcessState


@pytest.mark.asyncio
async def test_concurrent_process_creation():
    pm = ProcessManager(max_processes=1000)
    root = await pm.create_process("root_planner")
    await pm.transition_state(root.pid, ProcessState.INITIALIZING)
    await pm.transition_state(root.pid, ProcessState.READY)
    await pm.transition_state(root.pid, ProcessState.RUNNING)

    async def spawn_child(index: int):
        child = await pm.create_process(f"worker_{index}", ppid=root.pid)
        await pm.transition_state(child.pid, ProcessState.INITIALIZING)
        await pm.transition_state(child.pid, ProcessState.READY)
        await pm.transition_state(child.pid, ProcessState.RUNNING)
        await pm.transition_state(child.pid, ProcessState.TERMINATED)

    # Concurrently spawn 100 children
    tasks = [spawn_child(i) for i in range(100)]
    await asyncio.gather(*tasks)

    active = pm.list_processes(active_only=True)
    assert len(active) == 1  # Only root planner remains active

    all_procs = pm.list_processes(active_only=False)
    assert len(all_procs) == 101

    reaped = await pm.reap_zombies()
    assert len(reaped) == 100
