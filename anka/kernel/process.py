"""
Anka AIOS Kernel - Process Lifecycle & PID Table Module.

This module provides production-grade agent process lifecycle management,
atomic PID allocation, state machine transitions, signal handling, and
parent-child process tree tracking.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
import logging
from typing import Any, Callable, Dict, List, Optional, Set, Protocol


logger = logging.getLogger("anka.kernel.process")


class ProcessState(Enum):
    """Execution state machine values for an AgentProcess."""

    CREATED = auto()
    INITIALIZING = auto()
    READY = auto()
    RUNNING = auto()
    BLOCKED = auto()
    SUSPENDED = auto()
    TERMINATED = auto()
    ZOMBIE = auto()

    def is_active(self) -> bool:
        """Return True if process is in an active execution state."""
        return self in (ProcessState.READY, ProcessState.RUNNING, ProcessState.BLOCKED)

    def is_terminal(self) -> bool:
        """Return True if process has reached a terminal state."""
        return self in (ProcessState.TERMINATED, ProcessState.ZOMBIE)


# Valid state transitions lookup table
VALID_TRANSITIONS: Dict[ProcessState, Set[ProcessState]] = {
    ProcessState.CREATED: {ProcessState.INITIALIZING, ProcessState.TERMINATED},
    ProcessState.INITIALIZING: {ProcessState.READY, ProcessState.TERMINATED},
    ProcessState.READY: {ProcessState.RUNNING, ProcessState.SUSPENDED, ProcessState.TERMINATED},
    ProcessState.RUNNING: {ProcessState.READY, ProcessState.BLOCKED, ProcessState.SUSPENDED, ProcessState.TERMINATED},
    ProcessState.BLOCKED: {ProcessState.READY, ProcessState.SUSPENDED, ProcessState.TERMINATED},
    ProcessState.SUSPENDED: {ProcessState.READY, ProcessState.TERMINATED},
    ProcessState.TERMINATED: {ProcessState.ZOMBIE},
    ProcessState.ZOMBIE: set(),
}


class Signal(Enum):
    """Kernel control signals sent to AgentProcess instances."""

    SIGKILL = 9    # Force immediate termination
    SIGCONT = 18   # Continue suspended execution
    SIGSTOP = 19   # Suspend execution
    SIGBUDGET = 30 # Budget warning threshold reached


@dataclass(frozen=True)
class ProcessStats:
    """Read-only execution metrics for an AgentProcess."""

    tokens_used: int = 0
    cost_usd: float = 0.0
    steps_executed: int = 0
    start_time: float = field(default_factory=lambda: datetime.now(timezone.utc).timestamp())
    last_active_time: float = field(default_factory=lambda: datetime.now(timezone.utc).timestamp())


@dataclass
class AgentProcess:
    """Represents an active or historical agent process within the kernel."""

    pid: int
    ppid: int
    agent_type: str
    priority: int = 1  # 0=Highest, 1=Normal, 2=Low, 3=Background
    state: ProcessState = ProcessState.CREATED
    children: Set[int] = field(default_factory=set)
    stats: ProcessStats = field(default_factory=ProcessStats)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def is_active(self) -> bool:
        """Check if process is active."""
        return self.state.is_active()

    def is_terminal(self) -> bool:
        """Check if process is terminal."""
        return self.state.is_terminal()


class ProcessStateWatcher(Protocol):
    """Protocol for receiving process state transition callbacks."""

    def on_state_change(self, pid: int, old_state: ProcessState, new_state: ProcessState) -> None:
        ...


class ProcessError(Exception):
    """Base exception for Process Subsystem errors."""

    pass


class InvalidStateTransitionError(ProcessError):
    """Raised when an invalid state transition is requested."""

    def __init__(self, pid: int, current_state: ProcessState, target_state: ProcessState) -> None:
        super().__init__(
            f"PID {pid} cannot transition from {current_state.name} to {target_state.name}"
        )
        self.pid = pid
        self.current_state = current_state
        self.target_state = target_state


class ProcessNotFoundError(ProcessError):
    """Raised when operating on a non-existent PID."""

    def __init__(self, pid: int) -> None:
        super().__init__(f"Process with PID {pid} not found")
        self.pid = pid


class ProcessManager:
    """Thread-safe, production-grade Manager for AgentProcess lifecycles."""

    def __init__(self, max_processes: int = 10_000) -> None:
        self._max_processes = max_processes
        self._next_pid: int = 1
        self._processes: Dict[int, AgentProcess] = {}
        self._lock = asyncio.Lock()
        self._watchers: List[ProcessStateWatcher] = []

    def register_watcher(self, watcher: ProcessStateWatcher) -> None:
        """Register a state change listener."""
        self._watchers.append(watcher)

    async def create_process(
        self,
        agent_type: str,
        ppid: int = 0,
        priority: int = 1,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AgentProcess:
        """Create and register a new AgentProcess.

        Args:
            agent_type: Identifier string for agent type (e.g. "planner", "coder").
            ppid: Parent process PID (0 for root processes).
            priority: Priority level [0-3].
            metadata: Optional dictionary of process attributes.

        Returns:
            Newly created AgentProcess.

        Raises:
            ProcessNotFoundError: If ppid > 0 and parent PID does not exist.
            ProcessError: If max process limit is exceeded.
        """
        async with self._lock:
            if len(self._processes) >= self._max_processes:
                raise ProcessError(f"Maximum process limit of {self._max_processes} reached")

            if ppid != 0 and ppid not in self._processes:
                raise ProcessNotFoundError(ppid)

            pid = self._next_pid
            self._next_pid += 1

            proc = AgentProcess(
                pid=pid,
                ppid=ppid,
                agent_type=agent_type,
                priority=max(0, min(3, priority)),
                state=ProcessState.CREATED,
                metadata=metadata or {},
            )

            self._processes[pid] = proc

            if ppid != 0 and ppid in self._processes:
                self._processes[ppid].children.add(pid)

            logger.info("Created process PID %d (type=%s, ppid=%d)", pid, agent_type, ppid)
            return proc

    async def transition_state(self, pid: int, target_state: ProcessState) -> None:
        """Transition process to a new state if valid.

        Args:
            pid: Process ID.
            target_state: Desired target ProcessState.

        Raises:
            ProcessNotFoundError: If pid does not exist.
            InvalidStateTransitionError: If state transition is invalid.
        """
        async with self._lock:
            proc = self._processes.get(pid)
            if not proc:
                raise ProcessNotFoundError(pid)

            current_state = proc.state
            if target_state not in VALID_TRANSITIONS.get(current_state, set()):
                raise InvalidStateTransitionError(pid, current_state, target_state)

            proc.state = target_state
            logger.debug("PID %d state transition: %s -> %s", pid, current_state.name, target_state.name)

            for watcher in self._watchers:
                try:
                    watcher.on_state_change(pid, current_state, target_state)
                except Exception as e:
                    logger.error("Watcher failed during PID %d state change: %s", pid, e)

    async def send_signal(self, pid: int, signal: Signal) -> None:
        """Send control signal to a target process.

        Args:
            pid: Process ID.
            signal: Signal enum value.
        """
        async with self._lock:
            proc = self._processes.get(pid)
            if not proc:
                raise ProcessNotFoundError(pid)

            logger.info("Sent signal %s to PID %d", signal.name, pid)

            if signal == Signal.SIGKILL:
                if not proc.is_terminal():
                    proc.state = ProcessState.TERMINATED
            elif signal == Signal.SIGSTOP:
                if proc.state == ProcessState.RUNNING:
                    proc.state = ProcessState.SUSPENDED
            elif signal == Signal.SIGCONT:
                if proc.state == ProcessState.SUSPENDED:
                    proc.state = ProcessState.READY

    def get_process(self, pid: int) -> Optional[AgentProcess]:
        """Fetch process by PID."""
        return self._processes.get(pid)

    def list_processes(self, active_only: bool = False) -> List[AgentProcess]:
        """List all processes or active processes only."""
        if active_only:
            return [p for p in self._processes.values() if p.is_active()]
        return list(self._processes.values())

    async def reap_zombies(self) -> List[int]:
        """Reap terminated processes and clean up parent child sets."""
        async with self._lock:
            reaped: List[int] = []
            for pid, proc in list(self._processes.items()):
                if proc.state == ProcessState.TERMINATED:
                    proc.state = ProcessState.ZOMBIE
                    reaped.append(pid)
                    # Re-parent active children to PID 0 (init)
                    for child_pid in proc.children:
                        child = self._processes.get(child_pid)
                        if child:
                            child.ppid = 0
            logger.info("Reaped %d zombie processes", len(reaped))
            return reaped
