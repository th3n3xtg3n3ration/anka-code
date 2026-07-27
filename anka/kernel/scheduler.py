"""
Anka AI Kernel - Cooperative Multi-Level Feedback Queue Scheduler (MLFQ+)
"""

import asyncio
import logging
from typing import Dict, List, Optional
from anka.kernel.process import ProcessManager, ProcessState

logger = logging.getLogger("anka.kernel.scheduler")


class MLFQScheduler:
    """Cooperative Multi-Level Feedback Queue Scheduler for LLM Agent Processes.

    Preemption occurs cooperatively at yield points (between tool calls and API boundaries).
    """

    NUM_PRIORITIES = 4  # Queue 0 (Highest) to Queue 3 (Background)

    def __init__(self, process_mgr: ProcessManager) -> None:
        self.process_mgr = process_mgr
        self._queues: List[asyncio.Queue[int]] = [asyncio.Queue() for _ in range(self.NUM_PRIORITIES)]
        self._quantum: List[int] = [1, 2, 4, 8]  # Time quantums in steps
        self._execution_counts: Dict[int, int] = {}
        self._lock = asyncio.Lock()
        self._running_pid: Optional[int] = None

    async def enqueue(self, pid: int) -> None:
        """Enqueue process into appropriate priority queue."""
        proc = self.process_mgr.get_process(pid)
        if not proc or proc.state == ProcessState.TERMINATED:
            return

        priority = min(max(0, proc.priority), self.NUM_PRIORITIES - 1)
        if proc.state == ProcessState.CREATED:
            await self.process_mgr.transition_state(pid, ProcessState.INITIALIZING)
            await self.process_mgr.transition_state(pid, ProcessState.READY)
        elif proc.state != ProcessState.READY:
            await self.process_mgr.transition_state(pid, ProcessState.READY)
        await self._queues[priority].put(pid)
        logger.debug("Enqueued PID %d into Queue %d", pid, priority)

    async def schedule_next(self) -> Optional[int]:
        """Select next process to execute using MLFQ priority logic."""
        async with self._lock:
            for priority_level in range(self.NUM_PRIORITIES):
                queue = self._queues[priority_level]
                if not queue.empty():
                    pid = await queue.get()
                    proc = self.process_mgr.get_process(pid)
                    if proc and proc.is_active():
                        await self.process_mgr.transition_state(pid, ProcessState.RUNNING)
                        self._running_pid = pid
                        logger.debug("Scheduled PID %d from Priority Queue %d", pid, priority_level)
                        return pid
            self._running_pid = None
            return None

    async def yield_control(self, pid: int, steps_done: int = 1, completed: bool = False) -> None:
        """Cooperative yield point executed by agent process."""
        async with self._lock:
            proc = self.process_mgr.get_process(pid)
            if not proc:
                return

            if completed:
                if proc.state != ProcessState.TERMINATED:
                    await self.process_mgr.transition_state(pid, ProcessState.TERMINATED)
                logger.info("PID %d completed execution and terminated", pid)
                return

            # Check quantum usage and adjust priority
            current_priority = proc.priority
            quantum_limit = self._quantum[min(current_priority, self.NUM_PRIORITIES - 1)]

            if steps_done >= quantum_limit and current_priority < self.NUM_PRIORITIES - 1:
                # Demote priority level due to full quantum consumption
                proc.priority += 1
                logger.debug("Demoted PID %d priority: %d -> %d", pid, current_priority, proc.priority)

            await self.enqueue(pid)

    def get_running_pid(self) -> Optional[int]:
        return self._running_pid
