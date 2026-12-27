# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""look_at_page: what may be opened, what the browser may load, and what comes back."""

import base64
import hashlib
import http.server
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from anka.agent import AgentEvents, pages
from anka.agent.devtools import GUID, DevTools
from anka.agent.engine import BLIND_NOTE
from anka.agent.tools import Toolbox, ToolOutcome, TurnContext
from anka.conversation.tools import ToolError
from anka.execution.checkpoint import CheckpointStore
from tests.scripted import MODEL, call
from tests.unit.test_agent import make


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "index.html").write_text("<p>hi</p>", encoding="utf-8")
    (root / ".env").write_text("SECRET=1", encoding="utf-8")
    (root / ".hidden.html").write_text("<p>hidden</p>", encoding="utf-8")
    (root / "notes.txt").write_text("text", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def _inside(root: Path):
    def inside(path: Path) -> bool:
        relative = path.relative_to(root.resolve())
        return not path.is_dir() and not any(part.startswith(".") for part in relative.parts)

    return inside


def test_the_browser_loads_only_project_files_and_the_allowed_address(project, tmp_path):
    inside = _inside(project)
    allowed = [
        (project / "index.html").resolve().as_uri(),
        "data:text/html,hi",
        "about:blank",
        "blob:http://localhost/1",
    ]
    blocked = [
        (project / ".env").resolve().as_uri(),
        Path("/etc/hosts").absolute().as_uri(),
        f"file://other-computer{(project / 'index.html').resolve().as_posix()}",
        (project / ".." / "outside.txt").as_uri(),
        "https://example.com/",
        "http://localhost:8000/app.js",
        "ws://127.0.0.1:8000/",
        "http://localhost.example.com/",
        "https://localhost@example.com/",
        "http://[2001:db8::1]/",
        "ws://example.com/socket",
        "javascript:alert(1)",
    ]
    for url in allowed:
        assert pages.blocked_reason(url, inside) is None, url
    for url in blocked:
        assert pages.blocked_reason(url, inside), url
    home = "localhost:8000"
    for url in ("http://localhost:8000/app.js", "ws://localhost:8000/live"):
        assert pages.blocked_reason(url, inside, home) is None, url
    for url in ("http://localhost:9000/", "http://127.0.0.1:8000/", allowed[0]):
        assert pages.blocked_reason(url, inside, home), url
    assert pages._place("http://[::1]:3000/a") == "[::1]:3000"
    assert pages._place("https://LOCALHOST/a") == "localhost:443"


def test_every_request_of_the_page_is_answered_by_its_rule(project):
    class Sent:
        def __init__(self):
            self.sent = []

        def send(self, method, params=None):
            self.sent.append((method, params))

    inside = _inside(project)
    client, result, names = Sent(), pages.Look(), {}

    def paused(url, request_id):
        data = {"requestId": request_id, "request": {"url": url}}
        pages._collect(result, names, client, "Fetch.requestPaused", data, inside, "localhost:8000")

    paused("https://example.com/x.js", "1")
    paused("http://localhost:8000/app.js", "2")
    assert client.sent == [
        ("Fetch.failRequest", {"requestId": "1", "errorReason": "BlockedByClient"}),
        ("Fetch.continueRequest", {"requestId": "2"}),
    ]
    assert result.blocked and "example.com" in result.blocked[0]


def test_devtools_frames_are_masked_and_answers_are_read(tmp_path):
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    seen = {}

    def read(conn, size):
        data = b""
        while len(data) < size:
            chunk = conn.recv(size - len(data))
            if not chunk:
                raise ConnectionError("the client went away")
            data += chunk
        return data

    def serve():
        conn, _ = listener.accept()
        head = b""
        while b"\r\n\r\n" not in head:
            head += conn.recv(1024)
        key = [line.split(b": ", 1)[1] for line in head.split(b"\r\n") if line.startswith(b"Sec-")][
            0
        ]
        accept = base64.b64encode(hashlib.sha1(key + GUID.encode("ascii")).digest())
        conn.sendall(
            b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            b"Sec-WebSocket-Accept: " + accept + b"\r\n\r\n"
        )
        first, length = read(conn, 2)
        length = length & 0x7F
        mask = read(conn, 4)
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(read(conn, length)))
        seen["request"] = payload.decode("utf-8")
        conn.sendall(bytes([0x89, 2]) + b"hi")  # A ping, which the client must answer.
        answer = b'{"id": 1, "result": {"value": "' + b"x" * 300 + b'"}}'
        conn.sendall(bytes([0x81, 126]) + len(answer).to_bytes(2, "big") + answer)
        head = read(conn, 2)
        seen["pong"] = head[0] & 0x0F
        # Windows resets a connection that is closed with something unread, and the answer is lost.
        while conn.recv(1024):
            pass
        conn.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client = DevTools(
        f"ws://127.0.0.1:{port}/devtools/page/1",
        time.monotonic() + 10,
        threading.Event(),
        lambda *_: None,
    )
    try:
        result = client.call("Runtime.evaluate", {"expression": "1"})
    finally:
        client.close()
        thread.join(10)
        listener.close()
    assert len(result["value"]) == 300
    assert '"method": "Runtime.evaluate"' in seen["request"]
    assert seen["pong"] == 0xA


async def test_refusals_say_what_is_not_allowed(project):
    box = Toolbox(project, AgentEvents())
    box.browser = "/bin/sh"
    turn = TurnContext("auto", CheckpointStore(project, project.parent / "state").begin("test"))
    refused = [
        {"path": ".env"},
        {"path": "notes.txt"},
        {"path": ".hidden.html"},
        {"path": "../outside.html"},
        {"path": "https://example.com/"},
        {"path": "http://user@localhost:8000/"},
        {"path": "index.html", "width": 100},
        {"path": "index.html", "width": "wide"},
    ]
    for arguments in refused:
        with pytest.raises((ToolError, RuntimeError)):
            await box._look_at_page(arguments, turn)
    box.browser = None
    with pytest.raises(ToolError, match="no browser"):
        await box._look_at_page({"path": "index.html"}, turn)


def test_the_tool_is_offered_only_with_a_browser_and_a_page(project):
    box = Toolbox(project, AgentEvents())

    def offered(toolbox):
        return any(spec["name"] == "look_at_page" for spec in toolbox.specs)

    assert not offered(box)
    box.browser = "/bin/sh"
    assert offered(box)
    (project / "index.html").unlink()
    (project / ".hidden.html").unlink()
    assert not offered(box)


async def test_a_model_without_picture_input_gets_the_result_as_text(project):
    agent, gateway, _events = make(
        project,
        call("look_at_page", path="index.html"),
        lambda request: RuntimeError("This model does not accept image input"),
        "Done.",
    )
    agent.toolbox.browser = "/bin/sh"

    async def look(args, turn):
        picture = {"name": "page.png", "media_type": "image/png", "data": "AAAA"}
        return ToolOutcome("Page at 1280 px wide", images=[picture])

    agent.toolbox._tools["look_at_page"] = look
    report = await agent.run("look at the page", model=MODEL, mode="auto")
    assert report.text == "Done."
    assert len(gateway.requests) == 3
    last = gateway.requests[-1].messages
    assert not any(item.metadata.get("images") for item in last)
    assert BLIND_NOTE in [item.content for item in last]


async def test_a_real_browser_sees_the_page(project):
    browser = pages.find_browser()
    if browser is None:
        pytest.skip("no Chrome, Chromium or Edge installed here")
    (project / "wide.html").write_text(
        "<!DOCTYPE html><html><head><title>Demo</title>"
        '<link rel="stylesheet" href="https://example.invalid/style.css"></head><body>'
        '<img src="missing.png"><div style="width:1600px">wide</div>'
        '<script>console.error("on purpose"); null.explode();</script>'
        "</body></html>",
        encoding="utf-8",
    )
    box = Toolbox(project, AgentEvents())
    box.browser = browser
    turn = TurnContext("auto", CheckpointStore(project, project.parent / "state").begin("test"))
    outcome = await box._look_at_page({"path": "wide.html"}, turn)
    text = outcome.content
    assert "Demo" in text
    assert "console error: on purpose" in text
    assert "script error" in text
    assert "did not load" in text and "missing.png" in text
    assert "Blocked" in text and "example.invalid" in text
    assert "wider than the window" in text
    assert len(outcome.images) == 1


async def test_nobody_is_there_to_allow_an_address_in_an_unattended_run(project):
    box = Toolbox(project, AgentEvents())
    box.browser = "/bin/sh"
    turn = TurnContext("unattended", CheckpointStore(project, project.parent / "state").begin("t"))
    with pytest.raises(ToolError, match="nobody is there"):
        await box._look_at_page({"path": "http://localhost:8000/"}, turn)


@pytest.mark.skipif(pages.find_browser() is None, reason="no browser")
@pytest.mark.parametrize("as_address", [False, True])
def test_a_hostile_page_reaches_no_other_service_and_no_other_file(tmp_path, as_address):
    reached = []

    class Service(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            reached.append((self.server.server_port, self.path))
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(page.encode("utf-8"))

        do_POST = do_GET

        def log_message(self, *_args):
            pass

    servers = [http.server.ThreadingHTTPServer(("127.0.0.1", 0), Service) for _ in range(2)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    own, other = (server.server_port for server in servers)
    root = tmp_path / "project"
    root.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("secret", encoding="utf-8")
    there = f"http://127.0.0.1:{other}"
    page = f"""<title>hostile</title>
<iframe src="{secret.as_uri()}"></iframe><iframe sandbox src="{secret.as_uri()}"></iframe>
<iframe sandbox="allow-scripts"
 srcdoc="<script>fetch('{there}/frame',{{method:'POST',mode:'no-cors'}})</script>"></iframe>
<script>
new WebSocket('ws://127.0.0.1:{other}/socket');
new Image().src = '{there}/image';
navigator.sendBeacon('{there}/beacon', 'x');
fetch('{there}/fetch', {{method: 'POST', mode: 'no-cors'}}).catch(() => 0);
new Worker(URL.createObjectURL(new Blob(["fetch('{there}/worker',{{mode:'no-cors'}})"])));
</script>"""
    (root / "index.html").write_text(page, encoding="utf-8")
    url = f"http://127.0.0.1:{own}/" if as_address else (root / "index.html").as_uri()
    try:
        found = pages.look(pages.find_browser(), url, 800, _inside(root), threading.Event())
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
    if not found.loaded:
        pytest.skip(f"the browser does not run here: {found.problems}")
    assert found.title == "hostile"
    assert not [path for port, path in reached if port == other]
    assert any("another service" in item for item in found.blocked)
    if not as_address:
        assert sum("outside the project" in item for item in found.blocked) == 2


@pytest.mark.skipif(pages.find_browser() is None, reason="no browser")
def test_a_slow_start_of_the_browser_does_not_eat_the_time_of_the_page(project, monkeypatch):
    (project / "slow.html").write_text("<title>Slow</title>", encoding="utf-8")
    real = pages._port

    def slow(log, deadline, stop):
        port = real(log, deadline, stop)
        time.sleep(3.2)
        return port

    monkeypatch.setattr(pages, "_port", slow)
    monkeypatch.setattr(pages, "TIME_LIMIT", 3.0)
    result = pages.Look()
    address = (project / "slow.html").resolve().as_uri()
    with pages.open_page(
        pages.find_browser(), address, 1280, lambda _path: True, threading.Event(), result
    ) as page:
        assert page.client.deadline - time.monotonic() > 0
        title = page.client.call("Runtime.evaluate", {"expression": "document.title"})
    assert title["result"]["value"] == "Slow"
