# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Keeping a local model loaded: only when switched on, only for a local model, and no prompt sent."""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from anka.cli.config.manager import AnkaCLIConfig
from anka.gateway import AIGateway
from anka.models import ready
from anka.models.adapters.local_ollama import KEEP_ALIVE, load_model


@pytest.fixture
def ollama():
    """A stand-in for Ollama's API: it records what it is asked and answers like it."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            httpd.requests.append((self.path, json.loads(body)))
            reply = json.dumps({"done": True, "done_reason": "load"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *_args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    httpd.requests = []
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", httpd.requests
    httpd.shutdown()
    httpd.server_close()


def test_loading_sends_the_model_with_no_prompt_and_keep_alive(ollama):
    host, requests = ollama
    assert load_model("ollama/qwen3:4b", host) is True
    path, body = requests[0]
    assert path == "/api/generate"
    assert body == {"model": "qwen3:4b", "prompt": "", "stream": False, "keep_alive": KEEP_ALIVE}
    assert KEEP_ALIVE == "10m"


def test_a_server_that_is_not_there_is_a_no_not_a_crash():
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    host = f"http://127.0.0.1:{probe.getsockname()[1]}"
    probe.close()
    assert load_model("qwen3:4b", host, timeout=2) is False


def test_nothing_is_loaded_when_it_is_off_or_the_model_is_not_local(ollama):
    host, requests = ollama
    assert ready.start(False, "qwen3:4b", "ollama", host) is None
    assert ready.start(True, "claude-sonnet-5-6", "anthropic", host) is None
    assert ready.start(True, "", "ollama", host) is None
    assert requests == []


def test_a_switched_on_local_model_is_loaded_in_the_background(ollama):
    host, requests = ollama
    thread = ready.start(True, "qwen3:4b", "ollama", host)
    assert thread is not None
    thread.join(10)
    assert [body["model"] for _path, body in requests] == ["qwen3:4b"]


def test_the_real_gateway_says_which_provider_a_local_model_is_from(ollama):
    class Keys:
        def load_credentials(self):
            return None

    gateway = AIGateway(credential_manager=Keys())
    host, requests = ollama
    thread = ready.start_for(
        True, "ollama/qwen3:4b", gateway, type("C", (), {"ollama_host": host})()
    )
    assert thread is not None
    thread.join(10)
    assert requests[0][1]["model"] == "qwen3:4b"


def test_the_setting_is_off_by_default_and_only_the_users_own_file_sets_it():
    assert AnkaCLIConfig().keep_ready is False
    from anka.cli.config import manager

    assert "keep_ready" in manager.PERSONAL_SETTINGS
