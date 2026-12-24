"""Programs that keep running while the agent works, such as a development server."""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

from anka.execution.isolation import user_environment

MAX_RUNNING = 5
MAX_FRESH_BYTES = 16_000
# How long a start is watched: most mistakes show at once.
START_SECONDS = 3.0
MAX_WAIT_SECONDS = 30.0
STOP_SECONDS = 3.0


class Program:
    """One process with everything it started, and what it has printed."""

    def __init__(self, number: int, command: str, root_path: Path) -> None:
        self.number = number
        self.command = command
        self.started = time.monotonic()
        self._read = 0
        # Closed only with the program, so that late output can still be read.
        self._output = tempfile.TemporaryFile()
        self._process = subprocess.Popen(
            ["/bin/sh", "-c", command],
            cwd=root_path,
            env=user_environment(),
            stdin=subprocess.DEVNULL,
            stdout=self._output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    @property
    def running(self) -> bool:
        return self._process.poll() is None

    @property
    def state(self) -> str:
        return "running" if self.running else f"ended with exit code {self._process.returncode}"

    def has_news(self) -> bool:
        return os.fstat(self._output.fileno()).st_size > self._read

    def news(self) -> str:
        """Return what was printed since the last call; of very much, only the end."""
        size = os.fstat(self._output.fileno()).st_size
        start = max(self._read, size - MAX_FRESH_BYTES)
        skipped = start - self._read
        # pread leaves the offset alone, which the program shares.
        text = os.pread(self._output.fileno(), size - start, start).decode("utf-8", "replace")
        self._read = size
        return f"[... {skipped} bytes left out ...]\n{text}" if skipped else text

    async def stop(self) -> None:
        """Ask it to end, then make sure."""
        if self.running:
            self._signal(signal.SIGTERM)
            deadline = time.monotonic() + STOP_SECONDS
            while self.running and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
        self.kill()

    def kill(self) -> None:
        # Also what a program that has ended itself left behind.
        self._signal(signal.SIGKILL)
        self._process.wait()

    def _signal(self, number: int) -> None:
        try:
            os.killpg(self._process.pid, number)
        except (ProcessLookupError, PermissionError):
            pass


class Programs:
    """The programs of one console; they end with it."""

    def __init__(self, root_path: Path) -> None:
        self.root_path = root_path
        self.all: List[Program] = []

    @property
    def running(self) -> List[Program]:
        return [program for program in self.all if program.running]

    def find(self, number: Any) -> Program:
        for program in self.all:
            if str(program.number) == str(number).strip():
                return program
        known = ", ".join(f"{item.number} ({item.command})" for item in self.all) or "none"
        raise RuntimeError(f"there is no program {number}. Known: {known}")

    async def start(self, command: str) -> Program:
        if len(self.running) >= MAX_RUNNING:
            raise RuntimeError(f"{MAX_RUNNING} programs are running already; stop one first")
        program = Program(len(self.all) + 1, command, self.root_path)
        self.all.append(program)
        deadline = time.monotonic() + START_SECONDS
        while program.running and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        return program

    async def wait(self, program: Program, seconds: float) -> None:
        """Wait until the program prints something, ends, or the time is over."""
        deadline = time.monotonic() + min(MAX_WAIT_SECONDS, max(0.0, seconds))
        while program.running and not program.has_news() and time.monotonic() < deadline:
            await asyncio.sleep(0.1)

    def close(self) -> None:
        for program in self.all:
            program.kill()


NUMBER: Dict[str, Any] = {"type": "integer", "description": "The program's number"}
PROGRAM_SPECS: List[Dict[str, Any]] = [
    {
        "name": "start_program",
        "description": "Start a program that keeps running, such as a development server or a "
        "watcher, and return its first output. It runs outside the sandbox, so the user is asked. "
        "Use fetch_url or run_command to try it, and stop it when it is no longer needed.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The shell command, without & at the end",
                }
            },
            "required": ["command"],
        },
    },
    {
        "name": "read_program",
        "description": "Return what a started program has printed since you last looked, and "
        "whether it still runs.",
        "parameters": {
            "type": "object",
            "properties": {
                "number": NUMBER,
                "wait": {
                    "type": "integer",
                    "description": "Seconds to wait for output if there is none, at most 30",
                },
            },
            "required": ["number"],
        },
    },
    {
        "name": "stop_program",
        "description": "Stop a program you started, with everything it started.",
        "parameters": {
            "type": "object",
            "properties": {"number": NUMBER},
            "required": ["number"],
        },
    },
]
