# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Real dev servers, started the way the site check starts them: node and python as found here.

Nothing is installed. A server that prints its address late, one that crashes, a port already taken
by another program (left alone), and a Vite-like script that takes a free port on the command line.
"""

import asyncio
import json
import shutil
import socket

import pytest

from anka.agent import site_check, site_server
from anka.agent.programs import Programs

NODE = shutil.which("node")
PYTHON = shutil.which("python3")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed here")
needs_python = pytest.mark.skipif(PYTHON is None, reason="python3 is not installed here")

NODE_SERVER = """const http = require('http');
const at = process.argv.indexOf('--port');
const port = Number(at >= 0 ? process.argv[at + 1] : (process.env.PORT || 3000));
const delay = Number(process.env.DELAY || 0);
setTimeout(() => {
  http.createServer((q, s) => { s.setHeader('content-type', 'text/html'); s.end('<!doctype html><h1>hi</h1>'); })
    .listen(port, '127.0.0.1', () => console.log('Local: http://localhost:' + port + '/'));
}, delay * 1000);
"""


def _project(root, scripts, files=None):
    root.mkdir(parents=True, exist_ok=True)
    (root / "package.json").write_text(json.dumps({"name": "p", "scripts": scripts}))
    (root / "index.html").write_text("<!doctype html><h1>hi</h1>")
    for name, body in (files or {}).items():
        (root / name).write_text(body)
    return root


async def _trial(root, env=None, limit=30.0):
    plan = site_server.find(root)
    programs = Programs(root)
    item = await programs.start(plan.command, {"PYTHONUNBUFFERED": "1", **(env or {})})
    try:
        url = await site_check.wait_for_address(item, plan, limit=limit)
        told = "" if url else site_check.last_lines(item)
        answers = bool(url) and site_server.answers(url)
        return plan, url, answers, told
    finally:
        await item.stop()


@needs_node
def test_a_node_server_that_answers_is_found_by_its_printed_address(tmp_path):
    root = _project(tmp_path / "node", {"start": "node server.js"}, {"server.js": NODE_SERVER})
    plan, url, answers, _ = asyncio.run(_trial(root))
    assert plan.kind == "npm" and url == "http://localhost:3000" and answers


@needs_node
def test_a_server_that_needs_eight_seconds_is_waited_for(tmp_path):
    root = _project(tmp_path / "slow", {"start": "node server.js"}, {"server.js": NODE_SERVER})
    _, url, answers, _ = asyncio.run(_trial(root, {"DELAY": "8"}))
    assert url == "http://localhost:3000" and answers


@needs_node
def test_a_server_that_crashes_at_start_is_told_by_its_error_line(tmp_path):
    crash = "console.log('starting');\nthrow new Error('Cannot find module ./config');\n"
    root = _project(tmp_path / "crash", {"start": "node crash.js"}, {"crash.js": crash})
    _, url, _, told = asyncio.run(_trial(root, limit=20.0))
    assert url is None
    assert told.splitlines()[0].strip() == "Error: Cannot find module ./config"


@needs_node
def test_a_vite_like_server_takes_a_free_port_when_the_usual_one_is_taken(tmp_path):
    root = _project(tmp_path / "vite", {"dev": "node vite-like.js"}, {"vite-like.js": NODE_SERVER})
    taken = socket.socket()
    try:
        taken.bind(("127.0.0.1", 5173))
        taken.listen(1)
        held = True
    except OSError:
        held = False  # Another program holds it already: that is the case, and it stays as it is.
    try:
        plan, url, answers, _ = asyncio.run(_trial(root))
    finally:
        taken.close()
    assert plan.kind == "vite" and "--port" in plan.command
    assert url and answers
    if held:
        assert url != "http://localhost:5173"


@needs_python
def test_a_python_http_server_printing_late_is_found_because_its_output_is_not_held(tmp_path):
    root = _project(tmp_path / "py", {"start": "python3 -m http.server 8123 --bind 127.0.0.1"})
    # Python looks its own address up by name first, which took over 30 s on a macOS machine of GitHub.
    _, url, answers, _ = asyncio.run(_trial(root, limit=120.0))
    assert url == "http://127.0.0.1:8123" and answers


@needs_python
def test_a_fixed_port_taken_by_another_program_is_told_not_hidden(tmp_path):
    root = _project(tmp_path / "pytaken", {"start": "python3 -m http.server 8124 --bind 127.0.0.1"})
    taken = socket.socket()
    taken.bind(("127.0.0.1", 8124))
    taken.listen(1)
    try:
        _, url, _, told = asyncio.run(_trial(root, limit=20.0))
    finally:
        taken.close()
    assert url is None
    # Windows says the same in other words.
    assert "Address already in use" in told or "WinError 100" in told
