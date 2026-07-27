"""
Performance Benchmarks for anka/kernel/process.py
"""

import asyncio
import time

from anka.kernel.process import ProcessManager, ProcessState


async def bench_process_creation(n_processes: int = 10_000):
    pm = ProcessManager(max_processes=n_processes + 10)
    root = await pm.create_process("root")

    t0 = time.perf_counter()
    for _ in range(n_processes):
        await pm.create_process("worker", ppid=root.pid)
    dt = time.perf_counter() - t0

    rate = n_processes / dt
    latency_us = (dt / n_processes) * 1_000_000
    print(
        f"[BENCHMARK] Process Creation: {n_processes} procs in {dt:.4f}s ({rate:.0f} ops/sec, {latency_us:.2f} µs/op)"
    )


async def bench_state_transitions(n_transitions: int = 10_000):
    pm = ProcessManager()
    proc = await pm.create_process("worker")
    await pm.transition_state(proc.pid, ProcessState.INITIALIZING)
    await pm.transition_state(proc.pid, ProcessState.READY)

    t0 = time.perf_counter()
    for _ in range(n_transitions // 2):
        await pm.transition_state(proc.pid, ProcessState.RUNNING)
        await pm.transition_state(proc.pid, ProcessState.READY)
    dt = time.perf_counter() - t0

    rate = n_transitions / dt
    latency_us = (dt / n_transitions) * 1_000_000
    print(
        f"[BENCHMARK] State Transitions: {n_transitions} transitions in {dt:.4f}s ({rate:.0f} ops/sec, {latency_us:.2f} µs/op)"
    )


if __name__ == "__main__":
    asyncio.run(bench_process_creation())
    asyncio.run(bench_state_transitions())
