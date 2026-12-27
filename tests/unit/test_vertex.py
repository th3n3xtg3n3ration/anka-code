# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Gemini on Vertex: a bearer token from the environment, the Vertex path, and a clear word when it expired."""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from anka.cli.credentials import CredentialManager
from anka.gateway import AIGateway
from anka.models.adapters.google import GoogleAdapter, vertex_from_environment
from anka.models.adapters.http import ProviderError
from anka.protocols.messages import AnkaMessage, MessageRole

TOKEN = "test-token-123"
PROJECT, REGION, MODEL = "test-project", "europe-west4", "gemini-2.5-flash"
PATH = f"/v1/projects/{PROJECT}/locations/{REGION}/publishers/google/models/{MODEL}:generateContent"


@pytest.fixture
def no_google(monkeypatch):
    for name in (
        "GOOGLE_CLOUD_ACCESS_TOKEN",
        "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_CLOUD_REGION",
        "GOOGLE_CLOUD_LOCATION",
        "GEMINI_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


class Stand(BaseHTTPRequestHandler):
    """Answers like Vertex: the path, the bearer header and the body are checked on every call."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        server = self.server
        server.seen.append((self.path, dict(self.headers), body))
        problem = None
        if not re.fullmatch(
            r"/v1/projects/[^/]+/locations/[^/]+/publishers/google/models/[^:]+:generateContent",
            self.path,
        ):
            problem = "wrong path"
        elif "x-goog-api-key" in self.headers:
            problem = "a key must not be sent to Vertex"
        elif not body.get("contents"):
            problem = "contents are required"
        if problem:
            return self._send(400, {"error": {"message": problem}})
        if self.headers.get("Authorization") != f"Bearer {server.token}":
            return self._send(401, {"error": {"message": "UNAUTHENTICATED: token expired"}})
        self._send(200, server.reply)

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
def vertex_server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Stand)
    httpd.daemon_threads = True
    httpd.seen = []
    httpd.token = TOKEN
    httpd.reply = {
        "candidates": [{"content": {"parts": [{"text": "It is 1."}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 4},
    }
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def adapter(server, token=TOKEN):
    made = GoogleAdapter(
        model_name=MODEL,
        vertex={"token": token, "project": PROJECT, "region": REGION},
    )
    made.vertex_base = f"http://127.0.0.1:{server.server_port}"
    return made


async def test_a_call_goes_to_the_vertex_path_with_the_bearer_token(vertex_server):
    reply = await adapter(vertex_server).complete(
        [AnkaMessage(role=MessageRole.USER, content="What is x?")]
    )
    assert reply.content == "It is 1."
    assert (reply.tokens_input, reply.tokens_output) == (9, 4)
    assert reply.cost_known is False
    assert reply.cost_usd == 0.0
    path, headers, _body = vertex_server.seen[0]
    assert path == PATH
    assert headers["Authorization"] == f"Bearer {TOKEN}"


async def test_an_expired_token_says_how_to_get_a_new_one_and_never_shows_it(vertex_server):
    vertex_server.token = "another-token"
    with pytest.raises(ProviderError) as expired:
        await adapter(vertex_server).complete([AnkaMessage(role=MessageRole.USER, content="hi")])
    assert expired.value.status == 401
    assert expired.value.retryable is False
    assert "gcloud auth print-access-token" in str(expired.value)
    assert TOKEN not in str(expired.value)


def test_the_environment_gives_the_token_project_and_region_and_nothing_is_stored(
    no_google, monkeypatch
):
    assert vertex_from_environment() is None
    monkeypatch.setenv("GOOGLE_CLOUD_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", PROJECT)
    assert vertex_from_environment() is None  # No region yet.
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", REGION)
    assert vertex_from_environment() == {"token": TOKEN, "project": PROJECT, "region": REGION}


def test_the_real_credentials_and_router_know_vertex_models(no_google, monkeypatch):
    manager = CredentialManager()
    assert manager.load_credentials().is_provider_configured("vertex") is False
    monkeypatch.setenv("GOOGLE_CLOUD_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", PROJECT)
    monkeypatch.setenv("GOOGLE_CLOUD_REGION", REGION)
    creds = manager.load_credentials()
    assert creds.is_provider_configured("vertex") is True
    gateway = AIGateway(credential_manager=manager)
    model = "vertex/gemini-2.5-flash"
    assert gateway.resolve_provider_for_model(model) == "vertex"
    assert gateway.is_known_model(model) is True
    made = gateway._make_adapter(model, creds)
    assert made.model_name == MODEL
    assert made.vertex["project"] == PROJECT
