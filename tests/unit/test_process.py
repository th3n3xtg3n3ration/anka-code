"""
Unit Tests for anka/kernel/process.py
"""

import pytest
from anka.kernel.process import (
    AgentProcess,
    ProcessState,
    ProcessManager,
    ProcessNotFoundError,
    InvalidStateTransitionError,
    ProcessError,
    Signal,
    ProcessStateWatcher,
)


class MockWatcher(ProcessStateWatcher):
    def __init__(self) -> None:
        self.transitions = []

    def on_state_change(self, pid: int, old_state: ProcessState, new_state: ProcessState) -> None:
        self.transitions.append((pid, old_state, new_state))


@pytest.mark.asyncio
async def test_create_process_success():
    pm = ProcessManager()
    proc = await pm.create_process("planner", ppid=0, priority=1)
    assert proc.pid == 1
    assert proc.ppid == 0
    assert proc.agent_type == "planner"
    assert proc.state == ProcessState.CREATED
    assert proc.is_active() is False


@pytest.mark.asyncio
async def test_create_child_process():
    pm = ProcessManager()
    parent = await pm.create_process("planner")
    child = await pm.create_process("coder", ppid=parent.pid)

    assert child.ppid == parent.pid
    assert child.pid in parent.children


@pytest.mark.asyncio
async def test_create_process_invalid_parent():
    pm = ProcessManager()
    with pytest.raises(ProcessNotFoundError):
        await pm.create_process("coder", ppid=999)


@pytest.mark.asyncio
async def test_state_transitions():
    pm = ProcessManager()
    proc = await pm.create_process("planner")
    watcher = MockWatcher()
    pm.register_watcher(watcher)

    # CREATED -> INITIALIZING -> READY -> RUNNING -> TERMINATED -> ZOMBIE
    await pm.transition_state(proc.pid, ProcessState.INITIALIZING)
    assert proc.state == ProcessState.INITIALIZING

    await pm.transition_state(proc.pid, ProcessState.READY)
    assert proc.state == ProcessState.READY

    await pm.transition_state(proc.pid, ProcessState.RUNNING)
    assert proc.state == ProcessState.RUNNING
    assert proc.is_active() is True

    await pm.transition_state(proc.pid, ProcessState.TERMINATED)
    assert proc.state == ProcessState.TERMINATED
    assert proc.is_terminal() is True

    assert len(watcher.transitions) == 4


@pytest.mark.asyncio
async def test_invalid_state_transition():
    pm = ProcessManager()
    proc = await pm.create_process("planner")

    # CREATED -> RUNNING is invalid (must go through INITIALIZING/READY)
    with pytest.raises(InvalidStateTransitionError):
        await pm.transition_state(proc.pid, ProcessState.RUNNING)


@pytest.mark.asyncio
async def test_send_signals():
    pm = ProcessManager()
    proc = await pm.create_process("planner")
    await pm.transition_state(proc.pid, ProcessState.INITIALIZING)
    await pm.transition_state(proc.pid, ProcessState.READY)
    await pm.transition_state(proc.pid, ProcessState.RUNNING)

    # SIGSTOP suspends process
    await pm.send_signal(proc.pid, Signal.SIGSTOP)
    assert proc.state == ProcessState.SUSPENDED

    # SIGCONT resumes process to READY
    await pm.send_signal(proc.pid, Signal.SIGCONT)
    assert proc.state == ProcessState.READY

    # SIGKILL terminates process
    await pm.send_signal(proc.pid, Signal.SIGKILL)
    assert proc.state == ProcessState.TERMINATED


@pytest.mark.asyncio
async def test_reap_zombies():
    pm = ProcessManager()
    parent = await pm.create_process("planner")
    child = await pm.create_process("coder", ppid=parent.pid)

    await pm.transition_state(parent.pid, ProcessState.INITIALIZING)
    await pm.transition_state(parent.pid, ProcessState.TERMINATED)

    reaped = await pm.reap_zombies()
    assert parent.pid in reaped
    assert parent.state == ProcessState.ZOMBIE
    assert child.ppid == 0  # Re-parented to init (0)
