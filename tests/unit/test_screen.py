"""Tests for `anka screen`: loopback binding, token, Host check, endpoints, escaping."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from anka.screen import ScreenData
from anka.screen.data import redact
from anka.screen.server import ScreenServer

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Screen Test",
    "GIT_AUTHOR_EMAIL": "screen@example.invalid",
    "GIT_COMMITTER_NAME": "Screen Test",
    "GIT_COMMITTER_EMAIL": "screen@example.invalid",
}


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        env={**os.environ, **GIT_ENV},
    )


@pytest.fixture
def empty_project(tmp_path: Path) -> Path:
    workspace = tmp_path / "empty"
    workspace.mkdir()
    return workspace


@pytest.fixture
def populated_project(tmp_path: Path) -> Path:
    workspace = tmp_path / "populated"
    workspace.mkdir()
    _git(workspace, "init", "-q")
    (workspace / "app.py").write_text("print('hello')\n", encoding="utf-8")
    (workspace / ".anka.yaml").write_text("secret_marker: CONFIG-MARKER\n", encoding="utf-8")
    _git(workspace, "add", ".")
    _git(workspace, "commit", "-q", "-m", "init")
    (workspace / "app.py").write_text(
        "print('hello')\n# <img src=x onerror=alert(1)>\n", encoding="utf-8"
    )
    (workspace / ".anka.yaml").write_text("secret_marker: CONFIG-MARKER-2\n", encoding="utf-8")
    (workspace / "new_file.py").write_text("x = 1\n", encoding="utf-8")

    spec_dir = workspace / "specs" / "xss-probe"
    spec_dir.mkdir(parents=True)
    (spec_dir / "spec.md").write_text(
        "# Spec\n<img src=x onerror=alert(1)>\nRequirement one\n", encoding="utf-8"
    )
    bad_dir = workspace / "specs" / "bad name<b>"
    bad_dir.mkdir()
    (bad_dir / "spec.md").write_text("ignored\n", encoding="utf-8")
    (spec_dir / "secret.key").write_text("KEY-MATERIAL\n", encoding="utf-8")

    outside = workspace.parent / "outside-secret.md"
    outside.write_text("OUTSIDE-SECRET\n", encoding="utf-8")
    (workspace / "specs" / "linked").mkdir()
    os.symlink(outside, workspace / "specs" / "linked" / "leak.md")
    return workspace


@pytest.fixture
def sessions_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "sessions"
    directory.mkdir()
    session = {
        "session_id": "session-abc123",
        "model_name": "test-model",
        "created_at": "2026-01-01T00:00:00+00:00",
        "total_tokens": 10,
        "total_cost_usd": 0.5,
        "turns": [
            {
                "turn_id": "t1",
                "user_prompt": '<img src=x onerror="alert(1)"> api_key="sk-ant-abcdefghijklmnop1234"',
                "assistant_response": "ignored",
                "model_name": "test-model",
                "intent_group": "CHAT",
                "tokens_used": 5,
                "cost_usd": 0.25,
                "timestamp": "2026-01-01T00:00:01+00:00",
            }
        ],
    }
    (directory / "session-abc123.json").write_text(json.dumps(session), encoding="utf-8")
    (directory / "broken.json").write_text("{not json", encoding="utf-8")
    return directory


@pytest.fixture
def running_server(request, tmp_path):
    """Start a ScreenServer on a free loopback port for the test's project fixture."""
    workspace = request.getfixturevalue(request.param)
    sessions = (
        tmp_path / "no-sessions"
        if request.param == "empty_project"
        else request.getfixturevalue("sessions_dir")
    )
    data = ScreenData(workspace, sessions_dir=sessions)
    server = ScreenServer(workspace, port=0, token="test-token-value", data=data)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.daemon = True
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def _request(server, path, host=None, method="GET"):
    url = f"http://127.0.0.1:{server.port}{path}"
    req = urllib.request.Request(url, method=method)
    if host is not None:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def _good_host(server):
    return f"127.0.0.1:{server.port}"


@pytest.mark.parametrize("running_server", ["empty_project"], indirect=True)
def test_server_binds_loopback_only(running_server):
    assert running_server.server_address[0] == "127.0.0.1"
    assert running_server.url().startswith(f"http://127.0.0.1:{running_server.port}/")


@pytest.mark.parametrize("running_server", ["empty_project"], indirect=True)
def test_token_is_required(running_server):
    status, _, _ = _request(running_server, "/api/overview", host=_good_host(running_server))
    assert status == 401
    status, _, _ = _request(
        running_server, "/wrong-token/api/overview", host=_good_host(running_server)
    )
    assert status == 401
    status, _, _ = _request(running_server, "/", host=_good_host(running_server))
    assert status == 401
    status, _, body = _request(
        running_server, "/test-token-value/api/overview", host=_good_host(running_server)
    )
    assert status == 200
    assert json.loads(body)["anka_version"]


@pytest.mark.parametrize("running_server", ["empty_project"], indirect=True)
def test_wrong_host_is_rejected(running_server):
    for host in ("evil.example", f"evil.example:{running_server.port}", "127.0.0.1"):
        status, _, _ = _request(running_server, "/test-token-value/api/overview", host=host)
        assert status == 403, host
    for host in (_good_host(running_server), f"localhost:{running_server.port}"):
        status, _, _ = _request(running_server, "/test-token-value/api/overview", host=host)
        assert status == 200, host


@pytest.mark.parametrize("running_server", ["empty_project"], indirect=True)
def test_path_traversal_is_rejected(running_server):
    host = _good_host(running_server)
    for path in (
        "/test-token-value/../../etc/passwd",
        "/test-token-value/api/../../overview",
        "/test-token-value/api/overview/../overview",
        "/test-token-value/api/%2e%2e/overview",
        "/test-token-value/api/specs/../../../secret",
        "/../test-token-value/api/overview",
    ):
        status, _, body = _request(running_server, path, host=host)
        assert status in (401, 404), path
        assert b"root:" not in body


@pytest.mark.parametrize("running_server", ["empty_project"], indirect=True)
def test_no_cors_and_security_headers(running_server):
    _, headers, _ = _request(
        running_server, "/test-token-value/api/overview", host=_good_host(running_server)
    )
    lowered = {k.lower(): v for k, v in headers.items()}
    assert not any(k.startswith("access-control-") for k in lowered)
    assert "default-src 'none'" in lowered["content-security-policy"]
    assert lowered["x-content-type-options"] == "nosniff"
    assert lowered["referrer-policy"] == "no-referrer"


@pytest.mark.parametrize("running_server", ["empty_project"], indirect=True)
def test_non_get_methods_are_rejected(running_server):
    status, _, _ = _request(
        running_server,
        "/test-token-value/api/overview",
        host=_good_host(running_server),
        method="POST",
    )
    assert status >= 400


@pytest.mark.parametrize("running_server", ["empty_project"], indirect=True)
def test_endpoints_return_json_for_empty_project(running_server):
    host = _good_host(running_server)
    expected = {
        "overview": "anka_version",
        "approvals": "items",
        "changes": "files",
        "specs": "specs",
        "sessions": "sessions",
    }
    for name, key in expected.items():
        status, headers, body = _request(running_server, f"/test-token-value/api/{name}", host=host)
        assert status == 200, name
        assert headers["Content-Type"].startswith("application/json"), name
        payload = json.loads(body)
        assert key in payload, name
    changes = json.loads(_request(running_server, "/test-token-value/api/changes", host=host)[2])
    assert changes["is_git_repository"] is False
    sessions = json.loads(_request(running_server, "/test-token-value/api/sessions", host=host)[2])
    assert sessions["sessions"] == []


@pytest.mark.parametrize("running_server", ["populated_project"], indirect=True)
def test_endpoints_return_json_for_populated_project(running_server):
    host = _good_host(running_server)

    changes = json.loads(_request(running_server, "/test-token-value/api/changes", host=host)[2])
    assert changes["is_git_repository"] is True
    by_path = {item["path"]: item for item in changes["files"]}
    assert by_path["app.py"]["status"] == "modified"
    assert "onerror" in by_path["app.py"]["diff"]  # shown as data, escaped by the page
    assert by_path["new_file.py"]["status"] == "untracked"
    assert by_path[".anka.yaml"]["diff"] == ""
    assert by_path[".anka.yaml"]["diff_omitted"]
    assert (
        b"CONFIG-MARKER"
        not in _request(running_server, "/test-token-value/api/changes", host=host)[2]
    )

    specs = json.loads(_request(running_server, "/test-token-value/api/specs", host=host)[2])
    names = [spec["name"] for spec in specs["specs"]]
    assert "xss-probe" in names
    assert "bad name<b>" not in names  # names outside the safe pattern are skipped
    body = _request(running_server, "/test-token-value/api/specs", host=host)[2]
    assert b"OUTSIDE-SECRET" not in body
    assert b"KEY-MATERIAL" not in body

    sessions = json.loads(_request(running_server, "/test-token-value/api/sessions", host=host)[2])
    assert sessions["sessions"][0]["session_id"] == "session-abc123"
    assert len(sessions["sessions"]) == 1  # broken.json is skipped
    recent = sessions["recent_tasks"][0]
    assert "sk-ant-abcdefghijklmnop1234" not in recent["prompt"]
    assert "[redacted]" in recent["prompt"]

    overview = json.loads(_request(running_server, "/test-token-value/api/overview", host=host)[2])
    assert overview["is_git_repository"] is True


@pytest.mark.parametrize("running_server", ["populated_project"], indirect=True)
def test_page_is_served_and_escapes_data(running_server):
    host = _good_host(running_server)
    status, headers, body = _request(running_server, "/test-token-value/", host=host)
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    html = body.decode("utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert forbidden not in html
    assert "textContent" in html
    assert 'src="http' not in html and 'href="http' not in html  # no CDN assets
    assert "api/" in html
    # Data never gets embedded into the page itself.
    assert "<img src=x onerror" not in html


def test_redact_masks_keys_and_secret_pairs():
    text = "token=abc123 sk-ant-abcdefghijklmnop1234 password: hunter2 keep this"
    out = redact(text)
    assert "abc123" not in out
    assert "hunter2" not in out
    assert "sk-ant-abcdefghijklmnop1234" not in out
    assert "keep this" in out


def test_sessions_dir_is_read_without_writing(tmp_path, sessions_dir):
    before = sorted(p.name for p in sessions_dir.iterdir())
    ScreenData(tmp_path, sessions_dir=sessions_dir).sessions()
    assert sorted(p.name for p in sessions_dir.iterdir()) == before


def test_run_screen_stops_on_keyboard_interrupt(tmp_path, monkeypatch, empty_project):
    from anka.screen import server as server_module

    seen = []

    def fake_serve(self, poll_interval=0.5):
        raise KeyboardInterrupt

    monkeypatch.setattr(server_module.ScreenServer, "serve_forever", fake_serve)
    server_module.run_screen(empty_project, port=0, echo=seen.append)
    assert any("127.0.0.1" in line for line in seen)
    assert seen[-1] == "Anka screen stopped."
