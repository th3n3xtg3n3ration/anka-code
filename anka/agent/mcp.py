"""Tools from MCP servers: programs the user configured, spoken to over a pipe."""

from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from anka import __version__
from anka.cli.config.manager import McpServerConfig
from anka.execution.process import NEW_GROUP, WINDOWS, end_group, watch_group

PROTOCOL_VERSION = "2025-06-18"
START_SECONDS = 60.0
CALL_SECONDS = 300.0
MAX_MESSAGE_BYTES = 32 * 1024 * 1024
MAX_TOOLS_PER_SERVER = 100
MAX_DESCRIPTION_CHARS = 1_000
PREFIX = "mcp__"
VARIABLE = re.compile(r"\$\{(\w+)\}")


class McpError(RuntimeError):
    """A server that cannot be used, or that refused a request."""


@dataclass
class McpTool:
    """One tool of one server."""

    server: str
    name: str
    description: str
    schema: Dict[str, Any]
    # The server's own claim; it decides nothing without the user.
    read_only: bool = False
    # The name the model sees.
    public_name: str = ""

    @property
    def rule(self) -> str:
        return f"mcp:{self.server}:{self.name}"

    @property
    def spec(self) -> Dict[str, Any]:
        return {
            "name": self.public_name,
            "description": f"[{self.server}] {self.description}"[:MAX_DESCRIPTION_CHARS],
            "parameters": self.schema,
        }


@dataclass
class McpResult:
    text: str
    failed: bool = False


@dataclass
class McpServer:
    """One running server process."""

    name: str
    config: McpServerConfig
    root_path: Path
    tools: List[McpTool] = field(default_factory=list)
    error: str = ""

    def __post_init__(self) -> None:
        self._process: Optional[asyncio.subprocess.Process] = None
        self._reader: Optional[asyncio.Task[None]] = None
        self._waiting: Dict[int, asyncio.Future[Any]] = {}
        self._next_id = 0
        self._log: Any = None

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.returncode is None and not self.error

    async def start(self) -> None:
        """Start the program and ask for its tools; problems end up in ``error``."""
        self.error, self.tools = "", []
        try:
            await asyncio.wait_for(self._start(), START_SECONDS)
        except asyncio.TimeoutError:
            self.error = f"no answer within {START_SECONDS:.0f}s"
        except FileNotFoundError:
            self.error = f"{self.config.command} was not found"
        except (McpError, OSError, ValueError) as exc:
            self.error = str(exc) or type(exc).__name__
        except asyncio.CancelledError:
            await self.close()
            raise
        if self.error:
            error = self._with_log(self.error)
            await self.close()
            self.error = error

    async def _connect(self) -> None:
        self._log = tempfile.TemporaryFile()
        self._process = await asyncio.create_subprocess_exec(
            self.config.command,
            *self.config.args,
            cwd=self.root_path,
            env=self._environment(os.environ),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=self._log,
            limit=MAX_MESSAGE_BYTES,
            **NEW_GROUP,
        )
        watch_group(self._process.pid)
        self._reader = asyncio.ensure_future(self._read())

    async def _start(self) -> None:
        await self._connect()
        await self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "anka-code", "version": __version__},
            },
        )
        await self._send({"method": "notifications/initialized"})
        cursor: Optional[str] = None
        while len(self.tools) < MAX_TOOLS_PER_SERVER:
            page = await self._request("tools/list", {"cursor": cursor} if cursor else {})
            self.tools += [
                tool for item in page.get("tools") or [] if (tool := self._tool(item)) is not None
            ]
            cursor = page.get("nextCursor")
            if not cursor:
                break
        del self.tools[MAX_TOOLS_PER_SERVER:]

    def _environment(self, own: Mapping[str, str]) -> Dict[str, str]:
        """Pass on the user's environment without the keys of model providers."""
        env = {
            name: value
            for name, value in own.items()
            if not name.startswith("ANKA_") and not name.endswith("_API_KEY")
        }
        if WINDOWS:  # Python would write in an old code page there.
            env.setdefault("PYTHONUTF8", "1")
        for name, value in self.config.env.items():
            env[name] = filled_in(value, own)
        return env

    def _tool(self, item: Any) -> Optional[McpTool]:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            return None
        given = item.get("inputSchema")
        schema = {
            key: value
            for key, value in (given if isinstance(given, dict) else {}).items()
            if key != "$schema"
        }
        schema["type"] = "object"
        if not isinstance(schema.get("properties"), dict):
            schema["properties"] = {}
        notes = item.get("annotations")
        return McpTool(
            self.name,
            item["name"],
            str(item.get("description") or item.get("title") or ""),
            schema,
            read_only=isinstance(notes, dict) and notes.get("readOnlyHint") is True,
        )

    async def call(self, tool: McpTool, arguments: Dict[str, Any]) -> McpResult:
        """Run one tool."""
        if not self.running:
            raise McpError(f"the server {self.name} is not running")
        try:
            result = await asyncio.wait_for(
                self._request("tools/call", {"name": tool.name, "arguments": arguments}),
                CALL_SECONDS,
            )
        except asyncio.TimeoutError as exc:
            raise McpError(f"{self.name} did not answer within {CALL_SECONDS:.0f}s") from exc
        parts = [_text(item) for item in result.get("content") or [] if isinstance(item, dict)]
        if not parts and result.get("structuredContent") is not None:
            parts = [json.dumps(result["structuredContent"], ensure_ascii=False)]
        return McpResult("\n".join(parts), failed=result.get("isError") is True)

    # The protocol: one JSON document per line ----------------------------

    async def _send(self, message: Dict[str, Any]) -> None:
        assert self._process is not None and self._process.stdin is not None
        line = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False)
        try:
            self._process.stdin.write(line.encode("utf-8") + b"\n")
            await self._process.stdin.drain()
        except (ConnectionError, RuntimeError) as exc:
            raise McpError("the server has ended") from exc

    async def _request(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if self._reader is None or self._reader.done():
            raise McpError("the server has ended")
        self._next_id += 1
        number = self._next_id
        answer = asyncio.get_running_loop().create_future()
        self._waiting[number] = answer
        try:
            await self._send({"id": number, "method": method, "params": params})
            result = await answer
        except asyncio.CancelledError:
            if method == "tools/call" and self.running:
                await self._send(
                    {"method": "notifications/cancelled", "params": {"requestId": number}}
                )
            raise
        finally:
            self._waiting.pop(number, None)
        return result if isinstance(result, dict) else {}

    async def _read(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        try:
            while line := await self._process.stdout.readline():
                try:
                    message = json.loads(line)
                except ValueError:
                    continue  # Some programs also print ordinary text.
                if isinstance(message, dict):
                    await self._handle(message)
        except (ValueError, McpError):
            pass  # A message beyond the limit, or the program ended meanwhile.
        finally:
            for answer in self._waiting.values():
                if not answer.done():
                    answer.set_exception(McpError("the server has ended"))

    async def _handle(self, message: Dict[str, Any]) -> None:
        if "method" in message:
            if message.get("id") is None:
                return  # A notification.
            if message["method"] == "ping":
                await self._send({"id": message["id"], "result": {}})
            else:
                error = {"code": -32601, "message": "Not supported"}
                await self._send({"id": message["id"], "error": error})
            return
        answer = self._waiting.get(message.get("id"))  # type: ignore[arg-type]
        if answer is None or answer.done():
            return
        error = message.get("error")
        if error:
            text = error.get("message") if isinstance(error, dict) else error
            answer.set_exception(McpError(str(text)))
        else:
            answer.set_result(message.get("result"))

    def _with_log(self, error: str) -> str:
        """Add the last thing the program complained about."""
        if self._log is None:
            return error
        size = self._log.seek(0, os.SEEK_END)
        self._log.seek(max(0, size - 2_000))
        lines = self._log.read().decode("utf-8", errors="replace").strip().splitlines()
        return f"{error} ({lines[-1].strip()[:200]})" if lines else error

    async def close(self) -> None:
        """End the program and whatever it started."""
        process, self._process = self._process, None
        if process is not None:
            if process.stdin is not None:
                process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), 1.0)
            except asyncio.TimeoutError:
                pass
            end_group(process.pid)
            await process.wait()
        if self._reader is not None:
            self._reader.cancel()
            await asyncio.gather(self._reader, return_exceptions=True)
            self._reader = None
        if self._log is not None:
            self._log.close()
            self._log = None
        self.tools = []


def filled_in(value: str, variables: Mapping[str, str] = os.environ) -> str:
    """Replace ${NAME} by the user's variables."""
    missing = [word for word in VARIABLE.findall(value) if word not in variables]
    if missing:
        raise McpError(f"the environment variable {', '.join(missing)} is not set")
    return VARIABLE.sub(lambda match: variables[match.group(1)], value)


class McpHub:
    """All configured servers, started when they are first needed."""

    def __init__(self, servers: Dict[str, McpServerConfig], root_path: Path) -> None:
        from anka.agent.mcp_http import HttpMcpServer

        self.servers = [
            (HttpMcpServer if config.url else McpServer)(name, config, root_path)
            for name, config in servers.items()
            if config.enabled
        ]
        self.started = False
        self._tools: Dict[str, Tuple[McpServer, McpTool]] = {}

    async def start(self) -> List[str]:
        """Start everything once; return what went wrong."""
        if self.started:
            return []
        try:
            await asyncio.gather(*(server.start() for server in self.servers))
        except asyncio.CancelledError:
            await self.close()
            raise
        self.started = True
        self._tools = {}
        for server in self.servers:
            for tool in server.tools:
                tool.public_name = self._public_name(tool)
                self._tools[tool.public_name] = (server, tool)
        return [f"{server.name}: {server.error}" for server in self.servers if server.error]

    def _public_name(self, tool: McpTool) -> str:
        """Fit the providers' rules: letters, digits, _ and -, at most 64, unique."""
        name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{PREFIX}{tool.server}__{tool.name}")[:64]
        number = 2
        while name in self._tools:
            name = f"{name[:60]}_{number}"
            number += 1
        return name

    @property
    def specs(self) -> List[Dict[str, Any]]:
        return [tool.spec for _server, tool in self._tools.values()]

    def find(self, public_name: str) -> Optional[McpTool]:
        entry = self._tools.get(public_name)
        return entry[1] if entry is not None else None

    async def call(self, public_name: str, arguments: Dict[str, Any]) -> McpResult:
        server, tool = self._tools[public_name]
        return await server.call(tool, arguments)

    async def close(self) -> None:
        await asyncio.gather(*(server.close() for server in self.servers))
        self.started = False
        self._tools = {}


def _text(item: Dict[str, Any]) -> str:
    kind = item.get("type")
    if kind == "text":
        return str(item.get("text", ""))
    if kind == "resource":
        resource = item.get("resource") or {}
        return str(resource.get("text") or f"[resource {resource.get('uri', '')}]")
    if kind == "resource_link":
        return f"[resource {item.get('uri', '')}]"
    return f"[{kind} left out]"
