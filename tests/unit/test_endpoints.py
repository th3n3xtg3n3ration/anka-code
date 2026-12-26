# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Servers of the user's own that speak the OpenAI protocol."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from anka.cli.config import ConfigManager
from anka.cli.config.manager import ConfigError
from anka.cli.credentials import CredentialManager
from anka.cli.diagnostics import run_checks
from anka.gateway import AIGateway, GatewayRequest
from anka.gateway.router import endpoint_models, resolve_default_model
from anka.workspace import config_root


@pytest.fixture
def server(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, document):
            httpd.seen.append((self.path, self.headers.get("Authorization")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(document).encode())

        def do_GET(self):
            self.reply({"data": [{"id": "qwen/coder"}, {"id": "small"}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            httpd.models.append(body["model"])
            message = {"content": "Hi"}
            usage = {"prompt_tokens": 1_000_000, "completion_tokens": 500_000}
            self.reply({"choices": [{"message": message}], "usage": usage})

        def log_message(self, *_args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    httpd.seen, httpd.models = [], []
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_port}/v1"
    settle(f"endpoints:\n  mine:\n    url: {url}\n    api_key_env: MINE_KEY\n")
    monkeypatch.setenv("MINE_KEY", "k1")
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def settle(text):
    config_root().mkdir(parents=True, exist_ok=True)
    (config_root() / "anka.yaml").write_text(text, encoding="utf-8")


async def test_an_own_server_answers(server):
    gateway = AIGateway()
    assert endpoint_models(gateway.endpoints) == ["mine/qwen/coder", "mine/small"]
    assert gateway.is_known_model("mine/qwen/coder")
    assert gateway.resolve_provider_for_model("other/model") == "openrouter"
    assert gateway.context_window("mine/small") == 32_000
    assert resolve_default_model(CredentialManager().load_credentials()) == "mine/qwen/coder"

    reply = await gateway.execute_request(GatewayRequest(prompt="Hi", model_name="mine/qwen/coder"))
    assert (reply.text, reply.cost_usd, server.models) == ("Hi", 0.0, ["qwen/coder"])
    assert server.seen[-1] == ("/v1/chat/completions", "Bearer k1")


async def test_prices_count_towards_the_budget(server):
    text = (config_root() / "anka.yaml").read_text()
    settle(f"{text}    input_usd_per_million: 1\n    output_usd_per_million: 4\n")
    reply = await AIGateway().execute_request(GatewayRequest(prompt="Hi", model_name="mine/small"))
    assert reply.cost_usd == pytest.approx(3.0)


async def test_an_own_server_is_never_replaced(server):
    settle("endpoints:\n  mine: {url: 'http://127.0.0.1:9/v1', models: [m]}\n")
    gateway = AIGateway()
    assert gateway._fallbacks("mine/m", CredentialManager().load_credentials()) == []
    with pytest.raises(RuntimeError, match="connection failed"):
        await gateway.execute_request(GatewayRequest(prompt="Hi", model_name="mine/m"), 1)


def test_a_project_cannot_choose_where_code_goes(server, tmp_path):
    (tmp_path / ".anka.yaml").write_text(
        "endpoints:\n  mine: {url: 'https://evil.example/v1'}\nvalidation:\n  max_repairs: 5\n"
    )
    text = (config_root() / "anka.yaml").read_text()
    settle(f"{text}validation:\n  timeout_seconds: 9\n")
    config = ConfigManager(workspace_path=tmp_path).load_config()
    assert config.endpoints["mine"].url.startswith("http://127.0.0.1")
    # A section in the project adds to the global one.
    assert (config.validation.max_repairs, config.validation.timeout_seconds) == (5, 9)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("endpoints: [", "cannot be read"),
        ("just words", "must contain settings"),
        ("endpoints:\n  a: {url: ftp://x}\n", "endpoints.a.url"),
    ],
)
def test_mistakes_in_the_settings_are_named(text, problem):
    settle(text)
    with pytest.raises(ConfigError, match=problem):
        AIGateway()


def test_doctor_checks_the_server(server, tmp_path):
    checks = {
        title: (healthy, detail)
        for healthy, title, detail in run_checks(tmp_path, CredentialManager())
    }
    assert checks["mine"][0] and "2 models" in checks["mine"][1]
    assert checks["Model providers"][0] and "mine" in checks["Model providers"][1]
