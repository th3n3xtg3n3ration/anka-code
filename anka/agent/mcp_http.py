# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""MCP servers on the network, spoken to with one HTTP request per message."""

from __future__ import annotations

import asyncio
import copy
import http.client
import json
import threading
import urllib.error
import urllib.request
from typing import Any, Dict, Iterator, List, Optional
from urllib.parse import urlsplit

from anka.agent.mcp import (
    MAX_MESSAGE_BYTES,
    PROTOCOL_VERSION,
    McpError,
    McpServer,
    filled_in,
)
from anka.agent.mcp_oauth import (
    NoRedirect,
    challenge,
    is_loopback,
    private_host,
    remember_missing_scope,
    token_for,
)
from anka.agent.play import Say
from anka.models.adapters.http import in_daemon_thread

REASONS = {
    401: "access was refused (HTTP 401); check the headers in anka.yaml",
    403: "access was refused (HTTP 403)",
    404: "nothing answers at this address, or the session is over (HTTP 404)",
    405: "this address does not accept MCP requests (HTTP 405)",
}


class _Refusal(McpError):
    """An answer with an error status."""

    def __init__(self, status: int, wanted: Dict[str, str]) -> None:
        super().__init__(REASONS.get(status, f"the server answered with HTTP {status}"))
        self.status = status
        self.wanted = wanted


class HttpMcpServer(McpServer):
    """A server that is reached by its address."""

    def __post_init__(self) -> None:
        super().__post_init__()
        self._connected = False
        self._headers: Dict[str, str] = {}

    @property
    def running(self) -> bool:
        return self._connected and not self.error

    async def _connect(self) -> None:
        if urlsplit(self.config.url).scheme == "http" and not (
            (self.config.plain_home and private_host(self.config.url))
            or is_loopback(self.config.url)
        ):
            raise McpError(
                Say(
                    "its address is plain http, which is no longer used without your yes; say: connect {name} again, and answer the question",
                    name=self.name,
                )
            )
        self._headers = {name: filled_in(value) for name, value in self.config.headers.items()}
        self._connected = True

    async def _send(self, message: Dict[str, Any]) -> None:
        await self._post(message, None)

    async def _request(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        self._next_id += 1
        number = self._next_id
        try:
            answer = await self._post({"id": number, "method": method, "params": params}, number)
        except asyncio.CancelledError:
            if method == "tools/call" and self.running:
                notice = {"method": "notifications/cancelled", "params": {"requestId": number}}
                try:
                    await asyncio.wait_for(self._send(notice), 2.0)
                except (McpError, asyncio.TimeoutError):
                    pass
            raise
        if answer is None:
            raise McpError(Say("the server sent no answer"))
        if answer.get("error"):
            error = answer["error"]
            raise McpError(str(error.get("message") if isinstance(error, dict) else error))
        result = answer.get("result")
        result = result if isinstance(result, dict) else {}
        if method == "initialize":
            version = str(result.get("protocolVersion") or PROTOCOL_VERSION)
            self._headers["MCP-Protocol-Version"] = version
        return result

    async def _post(self, message: Dict[str, Any], number: Optional[int]) -> Any:
        """Send one message; return the answer to request ``number``."""
        loop = asyncio.get_running_loop()
        request = urllib.request.Request(
            self.config.url,
            data=json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode("utf-8"),
            headers={
                "User-Agent": "Anka",
                **self._headers,
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
        )

        def other(item: Dict[str, Any]) -> None:
            asyncio.ensure_future(self._reply(item))

        def work(abandoned: threading.Event) -> Optional[Dict[str, Any]]:
            with self._open(request) as response:
                session = response.headers.get("Mcp-Session-Id")
                if session:
                    self._headers["Mcp-Session-Id"] = session
                if number is None:
                    return None
                for item in _messages(response):
                    if abandoned.is_set():
                        return None
                    if "method" not in item and item.get("id") == number:
                        return item
                    # A list change comes without an id, and still has to reach the hub.
                    listed = item.get("method") == "notifications/tools/list_changed"
                    if item.get("method") and (item.get("id") is not None or listed):
                        loop.call_soon_threadsafe(other, item)
            return None

        return await in_daemon_thread(work)

    def _open(self, request: urllib.request.Request) -> Any:
        """Send a request as the signed-in user, unless the settings say who it is."""
        if any(name.lower() == "authorization" for name in self.config.headers):
            return _open(request, seconds=self.config.call_seconds)
        login = f"anka mcp login {self.name}"
        token = token_for(self.config.url)
        try:
            try:
                return _open(request, token, self.config.call_seconds)
            except _Refusal as exc:
                # It may have been withdrawn before its time.
                renewed = token_for(self.config.url, token) if token and exc.status == 401 else ""
                if not renewed:
                    raise
                return _open(request, renewed, self.config.call_seconds)
        except _Refusal as exc:
            if exc.status == 401:
                raise McpError(
                    Say(
                        "access was refused (HTTP 401); sign in with `{login}`, "
                        "or check the headers in anka.yaml",
                        login=login,
                    )
                ) from exc
            if token and exc.wanted.get("error") == "insufficient_scope":
                remember_missing_scope(self.config.url, exc.wanted.get("scope", ""))
                raise McpError(
                    Say(
                        "this needs more rights (HTTP 403); sign in again with `{login}`",
                        login=login,
                    )
                ) from exc
            raise

    async def _reply(self, message: Dict[str, Any]) -> None:
        try:
            await self._handle(message)
        except McpError:
            pass  # The request that waits for its answer reports the problem.

    async def close(self) -> None:
        """Tell the server that this session is over."""
        connected, self._connected = self._connected, False
        if connected and "Mcp-Session-Id" in self._headers:
            request = urllib.request.Request(
                self.config.url, headers=dict(self._headers), method="DELETE"
            )

            def work(_abandoned: threading.Event) -> None:
                with self._open(request):
                    pass

            try:
                await asyncio.wait_for(in_daemon_thread(work), 2.0)
            except (McpError, asyncio.TimeoutError):
                pass  # Servers may refuse this.
        self._headers = {}
        self.tools = []


def _open(request: urllib.request.Request, token: str = "", seconds: float = 300.0) -> Any:
    # A proxy handler changes the request it gets, which may be sent once more.
    request = copy.copy(request)
    request.headers = dict(request.headers)
    handlers: List[Any] = [NoRedirect()]
    if token:
        request.add_header("Authorization", f"Bearer {token}")
        if urlsplit(request.full_url).scheme == "http":
            # Only this computer is reached without https; a proxy would see the token.
            handlers.append(urllib.request.ProxyHandler({}))
    try:
        opener = urllib.request.build_opener(*handlers)
        return opener.open(request, timeout=seconds)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise _Refusal(exc.code, challenge(exc.headers)) from exc
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise McpError(
            Say("cannot be reached: {reason}", reason=getattr(exc, "reason", exc))
        ) from exc


def _messages(response: Any) -> Iterator[Dict[str, Any]]:
    """Read one JSON document, or a stream of events that each hold one."""
    try:
        if response.headers.get_content_type() != "text/event-stream":
            body = response.read(MAX_MESSAGE_BYTES)
            if body.strip():
                yield from _documents(body)
            return
        data, size = [], 0
        for line in response:
            line = line.rstrip(b"\r\n")
            if line.startswith(b"data:"):
                data.append(line[5:].strip())
                size += len(line)
                if size > MAX_MESSAGE_BYTES:
                    raise McpError(Say("the answer is too large"))
            elif not line and data:
                yield from _documents(b"\n".join(data))
                data, size = [], 0
        if data:
            yield from _documents(b"\n".join(data))
    except (OSError, http.client.HTTPException) as exc:
        raise McpError(Say("the connection broke: {reason}", reason=exc)) from exc


def _documents(body: bytes) -> Iterator[Dict[str, Any]]:
    try:
        document = json.loads(body)
    except ValueError as exc:
        raise McpError(Say("the server sent something that is not MCP")) from exc
    for item in document if isinstance(document, list) else [document]:
        if isinstance(item, dict):
            yield item
