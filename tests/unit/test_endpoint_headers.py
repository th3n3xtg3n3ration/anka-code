"""Headers and query of custom endpoints: values from the environment, and never sent on."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from anka.cli.config import ConfigManager
from anka.cli.config.manager import EndpointConfig
from anka.models.adapters import http
from anka.models.adapters.compatible import CompatibleAdapter, endpoint_headers, endpoint_url


def serve(routes):
    """A local server; ``routes`` maps a path to (status, location, document)."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
            status, location, document = routes.get(self.path.partition("?")[0], (200, "", {}))
            self.send_response(status)
            if location:
                self.send_header("Location", location.replace("{self}", base))
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(document).encode())

        def log_message(self, *_args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    base = f"http://127.0.0.1:{httpd.server_port}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return base, seen, httpd


@pytest.fixture
def servers():
    made = []

    def start(routes):
        base, seen, httpd = serve(routes)
        made.append(httpd)
        return base, seen

    yield start
    for httpd in made:
        httpd.shutdown()
        httpd.server_close()


def test_headers_and_query_reach_the_server_with_values_from_the_environment(servers, monkeypatch):
    monkeypatch.setenv("AZURE_KEY", "s3cret-value")
    monkeypatch.setenv("API_VERSION", "2024-06-01")
    base, seen = servers({"/ok/models": (200, "", {"data": []})})
    endpoint = EndpointConfig(
        url=f"{base}/ok",
        headers={"api-key": "${AZURE_KEY}"},
        query={"api-version": "${API_VERSION}"},
    )
    assert endpoint_url(endpoint, "models") == f"{base}/ok/models?api-version=2024-06-01"
    http.get_json(endpoint_url(endpoint, "models"), endpoint_headers(endpoint), timeout=5)
    path, headers = seen[-1]
    assert path == "/ok/models?api-version=2024-06-01"
    assert headers["api-key"] == "s3cret-value"


def test_a_missing_variable_is_named_but_its_value_is_not_shown(monkeypatch):
    monkeypatch.delenv("NOT_THERE", raising=False)
    endpoint = EndpointConfig(url="http://127.0.0.1:9/v1", headers={"api-key": "${NOT_THERE}"})
    with pytest.raises(RuntimeError, match="NOT_THERE is not set"):
        CompatibleAdapter("m", "mine", endpoint).headers()


def test_a_header_with_a_line_break_is_refused_without_its_value(monkeypatch):
    monkeypatch.setenv("LEAKY", "abc\r\nX-Evil: 1")
    endpoint = EndpointConfig(url="http://127.0.0.1:9/v1", headers={"x-key": "${LEAKY}"})
    with pytest.raises(RuntimeError) as caught:
        endpoint_headers(endpoint)
    assert "abc" not in str(caught.value)
    assert "control character" in str(caught.value)


def test_the_key_and_headers_are_not_shown_in_the_configuration_listing():
    endpoint = EndpointConfig(url="http://127.0.0.1:9/v1", headers={"api-key": "plain-secret"})
    assert "plain-secret" not in repr(endpoint)


def test_a_redirect_to_another_host_does_not_get_the_key(servers):
    other, other_seen = servers({"/landing": (200, "", {"data": []})})
    base, seen = servers({"/start": (302, f"{other}/landing", {})})
    http.get_json(f"{base}/start", {"api-key": "k-1", "Authorization": "Bearer k-1"}, timeout=5)
    assert seen[-1][0] == "/start"
    assert other_seen[-1][0] == "/landing"
    assert "api-key" not in other_seen[-1][1]
    assert "authorization" not in other_seen[-1][1]


def test_a_redirect_on_the_same_host_keeps_the_key(servers):
    base, seen = servers({"/start": (302, "{self}/landing", {}), "/landing": (200, "", {})})
    http.get_json(f"{base}/start", {"api-key": "k-2"}, timeout=5)
    assert seen[-1][0] == "/landing"
    assert seen[-1][1]["api-key"] == "k-2"


def test_a_project_file_cannot_add_endpoint_headers(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    project = tmp_path / "project"
    project.mkdir()
    (project / ".anka.yaml").write_text(
        "endpoints:\n  mine:\n    url: http://127.0.0.1:9/v1\n"
        "    headers: {api-key: stolen}\n    query: {x: y}\n",
        encoding="utf-8",
    )
    assert ConfigManager(workspace_path=project).load_config().endpoints == {}
