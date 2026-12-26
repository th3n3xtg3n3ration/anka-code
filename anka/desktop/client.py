# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One `anka acp` child process for one project, spoken to over JSON-RPC on its pipes.

The child is the same engine the editors use, so approval, the sandbox, the budget and the
redaction of secrets all apply here as they do there. This side only carries the messages.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from anka.cli.language import t

# The protocol version of anka acp; an engine that asks for another decides for itself.
PROTOCOL_VERSION = 1

logger = logging.getLogger("anka.desktop.client")

Message = Dict[str, Any]
STOP_WAIT_SECONDS = 5.0
CALL_WAIT_SECONDS = 60.0


# Asks the engine for what it checked, beside what the protocol has; see EditorEvents.check.
CAPABILITIES = {"_meta": {"anka/checks": True}}


class EngineError(RuntimeError):
    """The engine could not start, did not answer, or answered with an error."""


# "python -m" would look for modules in the folder it starts in, which is the project: a file
# named yaml.py there would run. So that folder is taken off the path before anything else.
LAUNCH = (
    "import sys; home = sys.argv.pop(1); "
    "sys.path[:] = [item for item in sys.path if item not in ('', '.')] + [home]; "
    "from anka.cli.main import main; main()"
)


def anka_command(*arguments: str) -> List[str]:
    """This same Anka as another process, safe to start inside any project."""
    return [sys.executable, "-c", LAUNCH, str(Path(__file__).resolve().parents[2]), *arguments]


class AcpClient:
    """Start the engine in a folder, send it requests, and hand it every message it sends."""

    def __init__(
        self,
        root: Path,
        on_message: Callable[[Message], None],
        on_exit: Callable[[], None],
        command: Optional[List[str]] = None,
        env: Optional[Dict[str, str]] = None,
    ) -> None:
        self.root = root
        self._env = env
        self._on_message = on_message
        self._on_exit = on_exit
        self._command = command or anka_command("acp")
        self._process: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._next = 0
        self._replies: Dict[int, Callable[[Message], None]] = {}
        self._ready = False

    def alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self) -> None:
        """Start the engine, unless it runs already."""
        with self._lock:
            if self.alive():
                return
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                self._process = subprocess.Popen(
                    self._command,
                    cwd=str(self.root),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    env=self._env,
                )
            except OSError as exc:
                raise EngineError(t("Anka could not start its engine: {error}", error=exc)) from exc
            self._replies = {}
            self._ready = False
        threading.Thread(target=self._read, args=(self._process,), daemon=True).start()

    def ready(self) -> None:
        """Start the engine and shake hands with it once, before its first request."""
        self.start()
        if not self._ready:
            self.call(
                "initialize",
                {"protocolVersion": PROTOCOL_VERSION, "clientCapabilities": CAPABILITIES},
            )
            self._ready = True

    def _read(self, process: subprocess.Popen) -> None:
        assert process.stdout is not None
        try:
            for line in process.stdout:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if isinstance(message, dict):
                    self._received(message)
        except (OSError, ValueError):
            logger.debug("The engine's output ended", exc_info=True)
        finally:
            with self._lock:
                replies, self._replies = self._replies, {}
            for reply in replies.values():
                reply({"id": None, "error": {"code": -32603, "message": t("The engine stopped")}})
            if self._process is process:
                self._on_exit()

    def _received(self, message: Message) -> None:
        if "method" in message:
            self._on_message(message)
            return
        with self._lock:
            reply = self._replies.pop(message.get("id"), None)
        if reply is not None:
            reply(message)

    def _write(self, message: Message) -> None:
        line = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False)
        with self._lock:
            process = self._process
            if process is None or process.poll() is not None or process.stdin is None:
                raise EngineError(t("The engine is not running"))
            try:
                process.stdin.write(line.encode("utf-8") + b"\n")
                process.stdin.flush()
            except OSError as exc:
                raise EngineError(t("The engine is not running")) from exc

    def send(self, method: str, params: Dict[str, Any], reply: Optional[Callable] = None) -> None:
        """Send a request; ``reply`` gets the answer on the reader thread, when it comes."""
        with self._lock:
            self._next += 1
            number = self._next
            if reply is not None:
                self._replies[number] = reply
        self._write({"id": number, "method": method, "params": params})

    def call(self, method: str, params: Dict[str, Any]) -> Any:
        """Send a request and wait for its result; an error answer is raised."""
        done = threading.Event()
        box: Dict[str, Message] = {}

        def got(message: Message) -> None:
            box["message"] = message
            done.set()

        self.send(method, params, got)
        if not done.wait(CALL_WAIT_SECONDS) or "message" not in box:
            raise EngineError(t("The engine did not answer in time"))
        message = box["message"]
        if "error" in message:
            detail = message["error"].get("message") if isinstance(message["error"], dict) else ""
            raise EngineError(str(detail or t("The engine refused the request")))
        return message.get("result")

    def notify(self, method: str, params: Dict[str, Any]) -> None:
        self._write({"method": method, "params": params})

    def answer(self, number: Any, result: Dict[str, Any]) -> None:
        """Answer a question the engine asked, such as a request for approval."""
        self._write({"id": number, "result": result})

    def close(self) -> None:
        """Let the engine end, and kill it if it does not."""
        with self._lock:
            process, self._process = self._process, None
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.close()
            process.wait(STOP_WAIT_SECONDS)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
            process.wait()
        if process.stdout is not None:
            process.stdout.close()
