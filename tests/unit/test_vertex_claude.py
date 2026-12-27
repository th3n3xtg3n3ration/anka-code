# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Claude on Vertex: rawPredict with anthropic_version and a bearer token; no key, no fast mode, cost unknown."""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from anka.gateway import AIGateway
from anka.models.adapters import anthropic
from anka.models.adapters.anthropic import VERTEX_VERSION, AnthropicAdapter
from anka.models.adapters.http import ProviderError
from anka.protocols.messages import AnkaMessage, MessageRole

TOKEN = "test-token-456"
PROJECT, REGION, MODEL = "test-project", "europe-west4", "claude-sonnet-5-6"
PATH = f"/v1/projects/{PROJECT}/locations/{REGION}/publishers/anthropic/models/{MODEL}:rawPredict"
REPLY = {
    "content": [{"type": "text", "text": "It is 1."}],
    "stop_reason": "end_turn",
    "usage": {"input_tokens": 9, "output_tokens": 4, "speed": "fast"},
}


class Stand(BaseHTTPRequestHandler):
    """Answers like Vertex's rawPredict: path, bearer header and body are checked on each call."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.path, dict(self.headers), body))
        if not re.fullmatch(
            r"/v1/projects/[^/]+/locations/[^/]+/publishers/anthropic/models/[^:]+:rawPredict",
            self.path,
        ):
            return self._send(400, {"error": {"message": "wrong path"}})
        if "x-api-key" in self.headers or "anthropic-version" in self.headers:
            return self._send(
                400, {"error": {"message": "Anthropic's own headers must not be sent"}}
            )
        if "model" in body or body.get("anthropic_version") != VERTEX_VERSION:
            return self._send(
                400, {"error": {"message": "the body names the version, not the model"}}
            )
        if self.headers.get("Authorization") != f"Bearer {self.server.token}":
            return self._send(401, {"error": {"message": "UNAUTHENTICATED"}})
        self._send(200, REPLY)

    def _send(self, status, document):
        data = json.dumps(document).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_args):
        pass


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Stand)
    httpd.daemon_threads = True
    httpd.seen, httpd.token = [], TOKEN
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def adapter(server, token=TOKEN, model=MODEL):
    made = AnthropicAdapter(
        model_name=model, vertex={"token": token, "project": PROJECT, "region": REGION}
    )
    made.vertex_base = f"http://127.0.0.1:{server.server_port}"
    return made


async def test_a_call_goes_to_raw_predict_with_the_version_and_the_bearer_token(server):
    made = adapter(server)
    made.speed = "fast"  # Google sets its own prices on Vertex: fast mode is not sent there.
    reply = await made.complete([AnkaMessage(role=MessageRole.USER, content="What is x?")])
    assert reply.content == "It is 1."
    path, headers, body = server.seen[0]
    assert path == PATH
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert body["anthropic_version"] == VERTEX_VERSION
    assert "model" not in body and "speed" not in body
    assert made.sent_speed is False
    assert reply.cost_known is False and reply.cost_usd == 0.0


async def test_an_expired_token_says_how_to_renew_and_never_shows_it(server):
    server.token = "another"
    with pytest.raises(ProviderError) as expired:
        await adapter(server).complete([AnkaMessage(role=MessageRole.USER, content="hi")])
    assert expired.value.status == 401 and expired.value.retryable is False
    assert "gcloud auth print-access-token" in str(expired.value)
    assert TOKEN not in str(expired.value)


async def test_a_stream_goes_to_stream_raw_predict(monkeypatch):
    seen = {}

    async def fake_stream(url, headers, payload, on_chunk, timeout):
        seen.update(url=url, headers=headers, payload=payload)

    monkeypatch.setattr(anthropic, "stream_json", fake_stream)
    made = AnthropicAdapter(
        model_name=MODEL, vertex={"token": TOKEN, "project": PROJECT, "region": REGION}
    )
    made.on_stream = lambda _kind, _text: None
    with pytest.raises(
        ProviderError
    ):  # The fake sends no end of reply; that is the point of the test.
        await made.complete([AnkaMessage(role=MessageRole.USER, content="hi")])
    assert seen["url"].endswith(f"{MODEL}:streamRawPredict")
    assert seen["headers"] == {"Authorization": f"Bearer {TOKEN}"}
    assert seen["payload"]["anthropic_version"] == VERTEX_VERSION


def test_the_router_sends_vertex_claude_to_the_anthropic_adapter_and_gemini_to_google(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLOUD_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", PROJECT)
    monkeypatch.setenv("GOOGLE_CLOUD_REGION", REGION)
    gateway = AIGateway()
    claude = gateway._make_adapter(f"vertex/{MODEL}", None)
    gemini = gateway._make_adapter("vertex/gemini-2.5-flash", None)
    assert isinstance(claude, AnthropicAdapter) and claude.vertex["project"] == PROJECT
    assert type(gemini).__name__ == "GoogleAdapter"
