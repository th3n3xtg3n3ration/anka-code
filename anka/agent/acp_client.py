# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Another coding agent on this computer, run through the Agent Client Protocol (ACP).

The user names the agent's command in its agent file. Anka starts it in a copy of the
project, sends one task, and reads the answer. The files it changed come back like the
changes of any helper, and reach the project only after the user's yes (apply_delegated).

The agent runs with its own tools, so it can write files without asking. Three things
hold it back: it starts inside Anka's sandbox where the system has one (it writes only in
its copy); every edit, delete or move it asks for must name places that resolve inside the
copy, links followed; and it is ended with its whole process group when it is stopped, when
its request fails, or when Anka itself is killed. The file system and terminal are not offered.
"""

from __future__ import annotations

import contextlib
import json
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from anka.execution.process import NEW_GROUP, end_group, ends_with_us, watch_group
from anka.execution.validation import split_command

# The protocol version this client speaks; the agent must answer with the same number.
PROTOCOL_VERSION = 1
# A line of the agent's output above this is not a protocol message: the agent is stopped.
MAX_LINE_BYTES = 4 * 1024 * 1024
# The answer taken over is cut to this, as the answers of other helpers are.
MAX_ANSWER_CHARS = 20_000
MAX_TOTAL_BYTES = 64 * 1024 * 1024
DEFAULT_TIMEOUT = 900.0
# A stopped or broken agent is ended within this many seconds, its group with it.
END_SECONDS = 2.0
# An agent that does not read what it is sent for this long is ended.
WRITE_SECONDS = 10.0
POLL_SECONDS = 0.1
# The kinds of tool call that may name places; each place must resolve inside the copy.
PLACED_KINDS = frozenset({"edit", "delete", "move"})
READ_KINDS = frozenset({"read", "search"})
METHOD_NOT_FOUND = -32601
INVALID_REQUEST = -32600
NAMED = re.compile(r"^\s*(?:let|have)\s+([a-z0-9_.:-]{1,80})\s+do\s*:\s*(.+)$", re.I | re.S)
NAMED_TR = re.compile(r"^\s*bunu\s+([a-z0-9_.:-]{1,80})\s+yap[sş][ıi]n\s*:\s*(.+)$", re.I | re.S)


class AcpError(RuntimeError):
    """The agent broke the protocol, failed, did not answer in time, or was stopped."""


def parse_command(command: str) -> List[str]:
    """Split the command the user wrote; it is run without a shell."""
    words = split_command(command)
    if not words or not all(word.strip() for word in words):
        raise AcpError("the agent has no command")
    return words


def named_request(text: str) -> Optional[Tuple[str, str]]:
    """``let AGENT do: task`` or ``bunu AGENT yapsın: task``: the agent's name and the task."""
    for pattern in (NAMED, NAMED_TR):
        found = pattern.match(text or "")
        if found:
            return found.group(1).lower(), found.group(2).strip()
    return None


def command_environment() -> Dict[str, str]:
    """The environment of the agent: the user's own, without Anka's keys and tokens.

    The same rule as for the commands the agent runs (anka/execution/isolation.py).
    """
    from anka.execution.isolation import user_environment

    env = user_environment()
    return env


def allow_kind(kind: str) -> bool:
    return kind in PLACED_KINDS or kind in READ_KINDS or kind == "think"


def places_of(params: Dict[str, Any]) -> List[str]:
    """Every path a permission request names: locations, diffs, and a plain raw path."""
    call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
    found: List[str] = []
    for item in call.get("locations") or []:
        if isinstance(item, dict) and isinstance(item.get("path"), str):
            found.append(item["path"])
    for item in call.get("content") or []:
        if (
            isinstance(item, dict)
            and item.get("type") == "diff"
            and isinstance(item.get("path"), str)
        ):
            found.append(item["path"])
    raw = call.get("rawInput")
    if isinstance(raw, dict) and isinstance(raw.get("path"), str):
        found.append(raw["path"])
    return found


def inside(root: Path, path: str) -> bool:
    """Whether a named path resolves inside ``root``; links are followed, ``..`` counts."""
    try:
        base = root.resolve(strict=False)
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = base / candidate
        resolved = candidate.resolve(strict=False)
    except (OSError, ValueError, RuntimeError):
        return False
    return resolved == base or resolved.is_relative_to(base)


def permitted(kind: str, root: Path, params: Dict[str, Any], allow: Callable[[str], bool]) -> bool:
    """The rule for one permission request; see the module comment."""
    if not allow(kind):
        return False
    places = places_of(params)
    if kind in PLACED_KINDS:
        # No place named, or one outside the copy: refused, since it cannot be checked.
        return bool(places) and all(inside(root, place) for place in places)
    if kind in READ_KINDS:
        return all(inside(root, place) for place in places)
    return kind == "think"


class AcpClient:
    """One agent process; one session in one folder, ended with its process group."""

    def __init__(
        self,
        argv: Sequence[str],
        cwd: Path,
        scratch: Path,
        allow: Callable[[str], bool] = allow_kind,
        timeout: float = DEFAULT_TIMEOUT,
        env: Optional[Dict[str, str]] = None,
        cancelled: Optional[threading.Event] = None,
    ) -> None:
        self.argv = list(argv)
        self.cwd = Path(cwd).resolve()
        self.scratch = Path(scratch)
        self.allow = allow
        self.timeout = timeout
        self.env = env if env is not None else command_environment()
        self.cancelled = cancelled or threading.Event()
        self.session_id = ""
        self.text: List[str] = []
        self.stop_reason = ""
        self._process: Optional[subprocess.Popen] = None
        self._guard: Optional[contextlib.ExitStack] = None
        self._write_lock = threading.Lock()
        self._lock = threading.Lock()
        self._next_id = 0
        self._waiting: Dict[int, Dict[str, Any]] = {}
        self._size = 0
        self._closed = threading.Event()
        self._writer: Optional[threading.Thread] = None

    def __enter__(self) -> "AcpClient":
        self.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    @property
    def pid(self) -> int:
        return self._process.pid if self._process is not None else 0

    def start(self) -> None:
        try:
            self._process = subprocess.Popen(
                self.argv,
                cwd=str(self.cwd),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=self.env,
                shell=False,
                **NEW_GROUP,
            )
        except OSError as exc:
            raise AcpError(f"the agent could not be started: {exc.strerror or exc}") from exc
        watch_group(self._process.pid)
        # If Anka itself is killed, the group is ended too, and the scratch folder removed.
        self._guard = contextlib.ExitStack()
        self._guard.enter_context(ends_with_us(self._process.pid, str(self.scratch)))
        threading.Thread(target=self._read, name="anka-acp-reader", daemon=True).start()

    def run(self, task: str) -> Tuple[str, str]:
        """Start, send one task, and return (status, answer). Status is done or stopped."""
        self.start()
        try:
            return self._session(task)
        except AcpError:
            if self.cancelled.is_set():
                return "stopped", "The agent was stopped."
            raise
        finally:
            self.close()

    def _session(self, task: str) -> Tuple[str, str]:
        initialized = self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "clientCapabilities": {
                    "fs": {"readTextFile": False, "writeTextFile": False},
                    "terminal": False,
                },
                "clientInfo": {"name": "anka", "version": "0"},
            },
        )
        if initialized.get("protocolVersion") != PROTOCOL_VERSION:
            raise AcpError("the agent speaks another protocol version")
        created = self.request("session/new", {"cwd": str(self.cwd), "mcpServers": []})
        self.session_id = str(created.get("sessionId") or "")
        if not self.session_id:
            raise AcpError("the agent gave no session")
        result = self.request(
            "session/prompt",
            {"sessionId": self.session_id, "prompt": [{"type": "text", "text": task}]},
        )
        self.stop_reason = str(result.get("stopReason") or "")
        if self.cancelled.is_set():
            return "stopped", "The agent was stopped."
        status = "done" if self.stop_reason == "end_turn" else "stopped"
        answer = "".join(self.text).strip() or "(no answer)"
        if len(answer) > MAX_ANSWER_CHARS:
            answer = answer[:MAX_ANSWER_CHARS] + " …"
        return status, answer

    def request(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            self._next_id += 1
            number = self._next_id
        slot: Dict[str, Any] = {"event": threading.Event()}
        self._waiting[number] = slot
        try:
            self._send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
            deadline = time.monotonic() + self.timeout
            while not slot["event"].wait(POLL_SECONDS):
                if self.cancelled.is_set():
                    self.close()
                    raise AcpError("the agent was stopped")
                if time.monotonic() >= deadline:
                    self.close()
                    raise AcpError(f"the agent did not answer {method} in time")
            if "error" in slot:
                raise AcpError(f"the agent refused {method}: {slot['error']}")
            result = slot.get("result")
            return result if isinstance(result, dict) else {}
        finally:
            self._waiting.pop(number, None)  # Given back on every way out, also a failure.

    def close(self) -> None:
        if self._closed.is_set():
            return
        self._closed.set()
        process = self._process
        if process is None:
            return
        # A write still blocked holds the pipe's lock: closing it would wait for that write.
        writing = self._writer is not None and self._writer.is_alive()
        if not writing:
            try:
                if process.stdin:
                    process.stdin.close()
                process.wait(timeout=END_SECONDS / 4)  # An agent that ends by itself needs no more.
            except (OSError, subprocess.TimeoutExpired):
                pass
        # The whole group, also after the agent itself has ended: what it started may still run.
        end_group(process.pid)
        try:
            process.wait(timeout=END_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
        if self._guard is not None:
            self._guard.close()
        # Only a request still unanswered is refused; one whose answer came first keeps it.
        for slot in list(self._waiting.values()):
            if not slot["event"].is_set():
                slot["error"] = "the agent stopped"
                slot["event"].set()
            slot["event"].set()

    def _send(self, message: Dict[str, Any]) -> None:
        process = self._process
        if process is None or process.stdin is None or self._closed.is_set():
            raise AcpError("the agent is not running")
        data = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
        failed: List[BaseException] = []

        def write() -> None:
            try:
                with self._write_lock:
                    process.stdin.write(data)
                    process.stdin.flush()
            except (OSError, ValueError) as exc:
                failed.append(exc)

        writer = threading.Thread(target=write, name="anka-acp-writer", daemon=True)
        self._writer = writer
        writer.start()
        writer.join(WRITE_SECONDS)
        if writer.is_alive():
            # The agent does not read what it is sent: it is ended, and the caller is told.
            self.close()
            raise AcpError("the agent does not read its input")
        if failed:
            raise AcpError("the agent stopped reading")

    def _read(self) -> None:
        process = self._process
        assert process is not None and process.stdout is not None
        try:
            for raw in iter(lambda: process.stdout.readline(MAX_LINE_BYTES + 1), b""):
                self._size += len(raw)
                if len(raw) > MAX_LINE_BYTES or self._size > MAX_TOTAL_BYTES:
                    break
                try:
                    message = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    # Logs on the output are not messages; they are ignored, not obeyed.
                    continue
                if isinstance(message, dict):
                    self._dispatch(message)
        finally:
            self.close()

    def _dispatch(self, message: Dict[str, Any]) -> None:
        method = message.get("method")
        if isinstance(method, str) and "id" in message:
            self._answer(message)
        elif isinstance(method, str):
            if method == "session/update":
                self._collect(message.get("params"))
        elif "id" in message:
            slot = self._waiting.get(message["id"])
            if slot is None:
                return
            if "error" in message:
                slot["error"] = str((message.get("error") or {}).get("message", "error"))[:300]
            else:
                slot["result"] = message.get("result")
            slot["event"].set()

    def _collect(self, params: Any) -> None:
        if not isinstance(params, dict):
            return
        update = params.get("update")
        if not isinstance(update, dict) or update.get("sessionUpdate") != "agent_message_chunk":
            return
        content = update.get("content")
        if isinstance(content, dict) and content.get("type") == "text":
            piece = str(content.get("text") or "")
            if sum(len(part) for part in self.text) < MAX_ANSWER_CHARS * 2:
                self.text.append(piece)

    def _answer(self, message: Dict[str, Any]) -> None:
        if message.get("method") != "session/request_permission":
            self._reply_error(message, METHOD_NOT_FOUND, "not offered by Anka")
            return
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
        kind = str(call.get("kind") or "other")
        options = [o for o in params.get("options") or [] if isinstance(o, dict)]
        wanted = "allow_once" if permitted(kind, self.cwd, params, self.allow) else "reject_once"
        chosen = next((o for o in options if o.get("kind") == wanted), None)
        if chosen is None:
            outcome: Dict[str, Any] = {"outcome": "cancelled"}
        else:
            outcome = {"outcome": "selected", "optionId": str(chosen.get("optionId"))}
        try:
            self._send({"jsonrpc": "2.0", "id": message["id"], "result": {"outcome": outcome}})
        except AcpError:
            pass  # The agent is gone; the run ends with it.

    def _reply_error(self, message: Dict[str, Any], code: int, text: str) -> None:
        try:
            self._send(
                {"jsonrpc": "2.0", "id": message["id"], "error": {"code": code, "message": text}}
            )
        except AcpError:
            pass


def run_task(
    command: str,
    folder: Path,
    task: str,
    scratch: Path,
    timeout: float = DEFAULT_TIMEOUT,
    cancelled: Optional[threading.Event] = None,
    argv: Optional[Sequence[str]] = None,
    env: Optional[Dict[str, str]] = None,
) -> Tuple[str, str]:
    """Run one task with the agent of ``command`` in ``folder``; return (status, answer).

    ``argv`` and ``env`` replace the command's own when the agent runs in the sandbox.
    """
    client = AcpClient(
        list(argv) if argv is not None else parse_command(command),
        folder,
        scratch,
        timeout=timeout,
        env=env,
        cancelled=cancelled,
    )
    try:
        return client.run(task)
    except AcpError as exc:
        return "stopped", f"The agent did not finish: {exc}"
    finally:
        client.close()


def run_in_copy(
    command: str,
    root_path: Path,
    task: str,
    mode: str,
    timeout: float = DEFAULT_TIMEOUT,
    cancelled: Optional[threading.Event] = None,
    sandboxed: bool = False,
    hosts: Sequence[str] = (),
    readonly: Sequence[Path] = (),
) -> Tuple[str, str, List[Any]]:
    """The helper form: the agent works in a copy; return (status, answer, changes to the copy)."""
    # Imported here: the copy code is only needed when such an agent is used.
    from anka.execution.workspace_copy import WorkspaceCopy

    if mode != "write":
        return "stopped", "An outside agent changes only a copy, so it needs mode write.", []
    with tempfile.TemporaryDirectory(prefix="anka-acp-") as folder:
        scratch = Path(folder)
        copy = WorkspaceCopy(root_path, scratch / "work")
        argv: Optional[List[str]] = None
        env: Optional[Dict[str, str]] = None
        proxy = None
        if sandboxed:
            from anka.execution.isolation import agent_command
            from anka.execution.netproxy import NetProxy

            words = parse_command(command)
            if hosts:
                proxy = NetProxy(list(hosts))
                proxy.start()
            try:
                argv, env = agent_command(
                    words,
                    scratch,
                    writable=[copy.root],
                    readonly=list(readonly),
                    proxy_port=proxy.port if proxy is not None else None,
                    extra_env=proxy.environment() if proxy is not None else None,
                )
            except RuntimeError as exc:
                if proxy is not None:
                    proxy.stop()
                return "stopped", f"The sandbox cannot start this agent: {exc}", []
        try:
            status, answer = run_task(
                command,
                copy.root,
                task,
                scratch,
                timeout,
                cancelled,
                argv=argv,
                env=env,
            )
        finally:
            if proxy is not None:
                proxy.stop()
        return status, answer, copy.changes()
