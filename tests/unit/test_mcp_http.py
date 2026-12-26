# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""MCP servers that are reached by an address."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pydantic import ValidationError

from anka.agent.mcp import McpHub
from anka.cli.config.manager import McpServerConfig


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def send(self, status, body=b"", kind="application/json", **headers):
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_DELETE(self):
        self.server.seen.append(("DELETE", dict(self.headers)))
        self.send(200)

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((message.get("method"), dict(self.headers)))
        self.server.messages.append(message)
        if self.server.status != 200:
            self.send(self.server.status, Location="/elsewhere")
            return
        number, method = message.get("id"), message.get("method")
        if number is None or method is None:
            self.send(202)
        elif method == "initialize":
            result = {"protocolVersion": "2025-03-26", "capabilities": {}}
            self.send(200, self.document(number, result), Mcp_Session_Id="s-1")
        elif method == "tools/list":
            tools = [
                {"name": "echo", "inputSchema": {}},
                {"name": "slow"},
                {"name": "bad"},
                {"name": "grow"},
            ]
            if self.server.grown:
                tools.append({"name": "later"})
            self.send(200, self.document(number, {"tools": tools}))
        elif message["params"]["name"] == "slow":
            self.server.release.wait(10)
            self.send(200, self.document(number, {}))
        elif message["params"]["name"] == "bad":
            self.send(200, b"<html>")
        elif message["params"]["name"] == "grow":
            # The list changes first, in the same stream as the answer.
            self.server.grown = True
            change = {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}
            body = (
                f"event: message\r\ndata: {json.dumps(change)}\r\n\r\n"
                f"event: message\r\ndata: {self.document(number, {}).decode()}\r\n\r\n"
            )
            self.send(200, body.encode(), "text/event-stream")
        else:
            text = message["params"]["arguments"]["text"]
            events = [
                {"jsonrpc": "2.0", "id": "p", "method": "ping"},
                {"jsonrpc": "2.0", "method": "notifications/progress"},
                json.loads(self.document(number, {"content": [{"type": "text", "text": text}]})),
            ]
            body = ": hello\n\n" + "".join(
                f"event: message\r\ndata: {json.dumps(item)}\r\n\r\n" for item in events
            )
            self.send(200, body.encode(), "text/event-stream; charset=utf-8")

    @staticmethod
    def document(number, result):
        return json.dumps({"jsonrpc": "2.0", "id": number, "result": result}).encode()


@pytest.fixture
def server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.seen, server.messages, server.status = [], [], 200
    server.grown = False
    server.release = threading.Event()
    server.url = f"http://127.0.0.1:{server.server_port}/mcp"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.release.set()
    server.shutdown()
    server.server_close()


def hub_for(server, tmp_path, **headers):
    return McpHub({"web": McpServerConfig(url=server.url, headers=headers)}, tmp_path)


async def test_a_session_from_start_to_end(server, tmp_path, monkeypatch):
    monkeypatch.setenv("MY_TOKEN", "t1")
    hub = hub_for(server, tmp_path, Authorization="Bearer ${MY_TOKEN}")
    assert await hub.start() == []
    result = await hub.call("mcp__web__echo", {"text": "çok iyi"})
    assert (result.text, result.failed) == ("çok iyi", False)
    for _ in range(100):  # The ping that arrived meanwhile is answered.
        if {"jsonrpc": "2.0", "id": "p", "result": {}} in server.messages:
            break
        await asyncio.sleep(0.02)
    else:
        raise AssertionError("no answer to ping")
    await hub.close()
    methods = [method for method, _headers in server.seen]
    assert methods[:3] == ["initialize", "notifications/initialized", "tools/list"]
    assert methods[-1] == "DELETE"
    assert all(headers["Authorization"] == "Bearer t1" for _method, headers in server.seen)
    later = server.seen[2][1]
    assert later["Mcp-Session-Id"] == "s-1" and later["Mcp-Protocol-Version"] == "2025-03-26"


@pytest.mark.parametrize("status, reason", [(401, "refused"), (302, "HTTP 302"), (500, "500")])
async def test_refusals_are_named_and_redirects_not_followed(server, tmp_path, status, reason):
    server.status = status
    hub = hub_for(server, tmp_path)
    [problem] = await hub.start()
    assert reason in problem and len(server.seen) == 1
    await hub.close()


async def test_missing_servers_and_variables_are_named(tmp_path):
    servers = {
        "gone": McpServerConfig(url="http://127.0.0.1:9/mcp"),
        "variable": McpServerConfig(url="http://127.0.0.1:9", headers={"A": "${NOT_SET_HERE}"}),
    }
    hub = McpHub(servers, tmp_path)
    gone, variable = await hub.start()
    assert "cannot be reached" in gone and "NOT_SET_HERE" in variable
    await hub.close()


async def test_a_call_can_be_stopped_and_nonsense_is_an_error(server, tmp_path):
    hub = hub_for(server, tmp_path)
    await hub.start()
    with pytest.raises(RuntimeError, match="not MCP"):
        await hub.call("mcp__web__bad", {})
    slow = asyncio.ensure_future(hub.call("mcp__web__slow", {}))
    await asyncio.sleep(0.2)
    slow.cancel()
    with pytest.raises(asyncio.CancelledError):
        await slow
    assert server.seen[-1][0] == "notifications/cancelled"
    await hub.close()


async def test_a_list_change_over_http_is_listed_again(server, tmp_path):
    hub = hub_for(server, tmp_path)
    await hub.start()
    assert "mcp__web__later" not in [spec["name"] for spec in hub.specs]
    await hub.call("mcp__web__grow", {})
    for _ in range(100):
        if "mcp__web__later" in [spec["name"] for spec in hub.specs]:
            break
        await asyncio.sleep(0.02)
    else:
        raise AssertionError("the new tool was not listed")
    await hub.close()


def test_a_server_has_a_command_or_an_address():
    for wrong in ({}, {"command": "x", "url": "http://x"}, {"url": "ftp://x"}):
        with pytest.raises(ValidationError):
            McpServerConfig(**wrong)
