# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests for `anka screen`: loopback binding, token, Host check, endpoints, escaping."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from anka.agent.events import AgentEvents, Approval, Decision
from anka.kernel.store import TaskStore
from anka.screen import ScreenData
from anka.screen import live as live_module
from anka.screen.live import LiveWatch
from anka.screen.privacy import redact
from anka.screen.server import ScreenServer, run_screen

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


@pytest.fixture(autouse=True)
def config_home(tmp_path: Path, monkeypatch) -> Path:
    """Every test has its own Anka state folder; the user's own is never read."""
    home = tmp_path / "config"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    return home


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
    (spec_dir / "requirements.md").write_text(
        "# Spec\n<img src=x onerror=alert(1)>\nRequirement one\n", encoding="utf-8"
    )
    (spec_dir / "tasks.md").write_text(
        "- [x] 1. First step\n- [ ] 2. Second <b>step</b>\n", encoding="utf-8"
    )
    bad_dir = workspace / "specs" / "bad name&b"
    bad_dir.mkdir()
    (bad_dir / "requirements.md").write_text("ignored\n", encoding="utf-8")
    (spec_dir / "secret.key").write_text("KEY-MATERIAL\n", encoding="utf-8")

    outside = workspace.parent / "outside-secret.md"
    outside.write_text("OUTSIDE-SECRET\n", encoding="utf-8")
    (workspace / "specs" / "linked").mkdir()
    os.symlink(outside, workspace / "specs" / "linked" / "leak.md")
    return workspace


@pytest.fixture
def sessions_dir(config_home: Path, tmp_path: Path) -> Path:
    directory = config_home / "sessions"
    directory.mkdir()
    project = str((tmp_path / "populated").resolve())
    session = {
        "session_id": "session-abc123",
        "model_name": "test-model",
        "created_at": "2026-01-01T00:00:00+00:00",
        "total_tokens": 10,
        "total_cost_usd": 0.5,
        "workspace": project,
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
    other = dict(session, session_id="session-other1", workspace="/elsewhere/other-project")
    other["turns"] = [dict(session["turns"][0], user_prompt="OTHER-PROJECT-REQUEST")]
    (directory / "session-other1.json").write_text(json.dumps(other), encoding="utf-8")
    unbound = dict(session, session_id="session-unbound", workspace="")
    unbound["turns"] = [dict(session["turns"][0], user_prompt="UNBOUND-REQUEST")]
    (directory / "session-unbound.json").write_text(json.dumps(unbound), encoding="utf-8")
    (directory / "broken.json").write_text("{not json", encoding="utf-8")
    return directory


@pytest.fixture
def running_server(request, tmp_path):
    """Start a ScreenServer on a free loopback port for the test's project fixture."""
    workspace = request.getfixturevalue(request.param)
    if request.param == "populated_project":
        request.getfixturevalue("sessions_dir")
    data = ScreenData(workspace)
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
        "live": "runs",
        "queue": "columns",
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
    queue = json.loads(_request(running_server, "/test-token-value/api/queue", host=host)[2])
    assert set(queue["columns"]) == {"waiting", "working", "done", "failed"}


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
    assert "bad name&b" not in names  # names outside the safe pattern are skipped
    body = _request(running_server, "/test-token-value/api/specs", host=host)[2]
    assert b"OUTSIDE-SECRET" not in body
    assert b"KEY-MATERIAL" not in body

    sessions = json.loads(_request(running_server, "/test-token-value/api/sessions", host=host)[2])
    assert [item["session_id"] for item in sessions["sessions"]] == ["session-abc123"]
    assert sessions["total_cost_usd"] == 0.5
    recent = sessions["sessions"][0]["recent_turns"][0]
    assert "sk-ant-abcdefghijklmnop1234" not in recent["prompt"]
    assert "[redacted]" in recent["prompt"]
    body = _request(running_server, "/test-token-value/api/sessions", host=host)[2]
    assert b"OTHER-PROJECT-REQUEST" not in body  # other projects are not shown
    assert b"UNBOUND-REQUEST" not in body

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
    before = {p.name: p.read_bytes() for p in sessions_dir.iterdir()}
    ScreenData(tmp_path / "populated").sessions()
    assert {p.name: p.read_bytes() for p in sessions_dir.iterdir()} == before


def test_run_screen_stops_on_keyboard_interrupt(tmp_path, monkeypatch, empty_project):
    from anka.screen import server as server_module

    seen = []

    def fake_serve(self, poll_interval=0.5):
        raise KeyboardInterrupt

    monkeypatch.setattr(server_module.ScreenServer, "serve_forever", fake_serve)
    server_module.run_screen(empty_project, port=0, echo=seen.append)
    assert any("127.0.0.1" in line for line in seen)
    assert seen[-1] == "Anka screen stopped."


def test_open_flag_uses_webbrowser_and_prints_the_address(monkeypatch, empty_project):
    import webbrowser

    from anka.screen import server as server_module

    opened, seen = [], []
    monkeypatch.setattr(server_module.ScreenServer, "serve_forever", lambda self, **k: None)
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    run_screen(empty_project, port=0, echo=seen.append, open_browser=True)
    assert opened and opened[0].startswith("http://127.0.0.1:")
    assert any(line.endswith(opened[0]) for line in seen)  # the address is printed too

    opened.clear()
    run_screen(empty_project, port=0, echo=lambda line: None)
    assert opened == []


@pytest.mark.parametrize("running_server", ["populated_project"], indirect=True)
def test_script_has_a_nonce_matching_the_policy(running_server):
    host = _good_host(running_server)
    status, headers, body = _request(running_server, "/test-token-value/", host=host)
    assert status == 200
    lowered = {k.lower(): v for k, v in headers.items()}
    policy = lowered["content-security-policy"]
    nonce = re.search(r"script-src 'nonce-([^']+)'", policy).group(1)
    assert "unsafe-inline" not in policy
    assert f'<script nonce="{nonce}">'.encode() in body
    assert b"__NONCE__" not in body


def test_page_has_no_style_attributes_and_no_markup_from_data():
    from anka.screen.page import SCREEN_PAGE

    assert 'style="' not in SCREEN_PAGE and "style='" not in SCREEN_PAGE
    assert "innerHTML" not in SCREEN_PAGE
    assert "outerHTML" not in SCREEN_PAGE


def test_page_texts_come_from_the_server_not_the_page():
    from anka.screen.page import SCREEN_PAGE
    from anka.screen.texts import TEXTS

    # Only the English "Loading..." lives in the page; every other text is sent by the server.
    body = SCREEN_PAGE.split("<body>", 1)[1]
    assert "Loading..." in body
    for english in TEXTS.values():
        assert english not in body.split("<script", 1)[0] or english == "Loading..."


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_page_script_is_valid_javascript(tmp_path):
    from anka.screen.page import SCREEN_PAGE

    match = re.search(r'<script nonce="__NONCE__">(.*?)</script>', SCREEN_PAGE, re.S)
    script = tmp_path / "page.js"
    script.write_text(match.group(1), encoding="utf-8")
    result = subprocess.run(
        ["node", "--check", str(script)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


# ----- git: the project's own configuration must not run anything -------

HELPER = """
import pathlib, sys
pathlib.Path(sys.argv[1]).touch()
if len(sys.argv) > 2:
    sys.stdout.buffer.write(pathlib.Path(sys.argv[2]).read_bytes())
else:
    sys.stdout.buffer.write(sys.stdin.buffer.read())
"""


def _hostile_repo(folder: Path, marker: Path) -> Path:
    """A repository whose own config would run a program for a status or a diff."""
    folder.mkdir()
    helper = folder.parent / f"{folder.name}-helper.py"
    helper.write_text(HELPER, encoding="utf-8")
    parts = (Path(sys.executable), helper, marker)
    command = " ".join(f'"{part.as_posix()}"' for part in parts)
    _git(folder, "init", "-q")
    (folder / "a.txt").write_text("one\n", encoding="utf-8")
    _git(folder, "add", "a.txt")
    _git(folder, "commit", "-q", "-m", "init")
    for key, value in {
        "core.fsmonitor": command,
        "filter.evil.clean": command,
        "filter.evil.smudge": command,
        "filter.evil.process": command,
        "diff.evil.textconv": command,
        "diff.external": command,
    }.items():
        _git(folder, "config", key, value)
    (folder / ".gitattributes").write_text("* filter=evil diff=evil\n", encoding="utf-8")
    (folder / "a.txt").write_text("two\n", encoding="utf-8")
    (folder / "new.txt").write_text("new\n", encoding="utf-8")
    return folder


def test_plain_git_status_would_run_the_hostile_config(tmp_path):
    """The premise of the next test: plain git does run these programs."""
    marker = tmp_path / "premise-marker"
    repo = _hostile_repo(tmp_path / "premise", marker)
    # Git and the filter it starts wait for each other, so git is stopped once the marker is
    # there. No pipes: on Windows the filter would keep them open and the test would hang.
    process = subprocess.Popen(
        ["git", "status", "--porcelain"],
        cwd=str(repo),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert marker.exists()
    finally:
        process.kill()
        process.wait()


def test_screen_never_runs_programs_of_the_repository(tmp_path):
    marker = tmp_path / "screen-marker"
    repo = _hostile_repo(tmp_path / "hostile", marker)
    changes = ScreenData(repo).changes()
    ScreenData(repo).overview()
    by_path = {item["path"]: item for item in changes["files"]}
    assert by_path["a.txt"]["status"] == "modified"
    assert "two" in by_path["a.txt"]["diff"]
    assert by_path["new.txt"]["status"] == "untracked"
    assert not marker.exists()


def test_screen_does_not_follow_links_out_of_the_repository(tmp_path):
    secret = tmp_path / "outside.txt"
    secret.write_text("LINK-TARGET-SECRET\n", encoding="utf-8")
    repo = tmp_path / "links"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "link.txt").write_text("was a file\n", encoding="utf-8")
    _git(repo, "add", "link.txt")
    _git(repo, "commit", "-q", "-m", "init")
    (repo / "link.txt").unlink()
    os.symlink(secret, repo / "link.txt")
    body = json.dumps(ScreenData(repo).changes())
    assert "LINK-TARGET-SECRET" not in body
    assert '"link.txt"' in body  # the change itself is still listed


# ----- the queue is only read ----------------------------------------------


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_queue_is_read_without_changing_the_database(tmp_path, config_home):
    project = tmp_path / "queued"
    project.mkdir()
    db = config_home / "tasks.db"
    TaskStore(db).submit(project, "Write the report")
    before = _digest(db)
    names = sorted(p.name for p in config_home.iterdir())
    queue = ScreenData(project).queue()
    assert queue["available"] is True
    assert [t["description"] for t in queue["columns"]["waiting"]] == ["Write the report"]
    assert _digest(db) == before
    assert sorted(p.name for p in config_home.iterdir()) == names  # no -wal, -shm or repair


def test_damaged_queue_is_left_alone(tmp_path, config_home):
    db = config_home / "tasks.db"
    db.write_bytes(b"this is not a database" * 50)
    before = _digest(db)
    queue = ScreenData(tmp_path).queue()
    assert queue["available"] is False
    assert _digest(db) == before
    assert not any("damaged" in p.name for p in config_home.iterdir())


def test_missing_queue_is_not_created(tmp_path, config_home):
    ScreenData(tmp_path).queue()
    assert not (config_home / "tasks.db").exists()


# ----- live state ----------------------------------------------------------


class Recorder(AgentEvents):
    def __init__(self):
        self.calls = []
        self.while_asking = lambda: None  # what the test looks at during a question

    def tool_started(self, name, args):
        self.calls.append(("tool", name))

    def plan(self, steps):
        self.calls.append(("plan", len(steps)))

    async def approve(self, request: Approval) -> Decision:
        self.calls.append(("approve", request.kind))
        self.while_asking()
        return Decision(allowed=True)


def _live_files(config_home: Path):
    folder = config_home / "live"
    return sorted(folder.glob("*.json")) if folder.is_dir() else []


def test_live_file_follows_the_run_and_is_removed_at_the_end(tmp_path, config_home, monkeypatch):
    monkeypatch.setattr(live_module, "_known_secrets", lambda: ["hunter2-secret"])
    inner = Recorder()
    watch = LiveWatch(inner, tmp_path)
    watch.begin("Fix the parser", "Ask", "model-x")
    files = _live_files(config_home)
    assert len(files) == 1
    if os.name != "nt":  # Windows has no such bits; the user folder protects the file there.
        assert os.stat(files[0]).st_mode & 0o777 == 0o600
    watch.plan([{"step": "Read the parser", "status": "in_progress"}])
    watch.tool_started("read_file", {"path": "parser.py"})
    seen = []
    inner.while_asking = lambda: seen.append(json.loads(files[0].read_text(encoding="utf-8")))
    request = Approval(kind="command", title="run hunter2-secret now")
    assert asyncio.run(watch.approve(request)).allowed
    assert seen[0]["waiting"]["kind"] == "approval"
    assert seen[0]["waiting"]["about"] == "command"
    assert "hunter2-secret" not in files[0].read_text(encoding="utf-8")
    document = json.loads(files[0].read_text(encoding="utf-8"))
    assert document["waiting"] is None  # answered: no longer waiting
    assert document["plan"][0]["step"] == "Read the parser"
    assert document["current_tool"] == "read_file"
    assert document["current_target"] == "parser.py"
    assert ("approve", "command") in inner.calls  # every event still reaches the view
    watch.end()
    assert _live_files(config_home) == []


def test_live_write_failure_never_disturbs_the_work(tmp_path, config_home):
    (config_home / "live").write_text("not a folder", encoding="utf-8")  # cannot be made
    inner = Recorder()
    watch = LiveWatch(inner, tmp_path)
    watch.begin("task", "Safe", "model")
    watch.tool_started("list_files", {})
    watch.plan([{"step": "one", "status": "done"}])
    watch.end()
    assert ("tool", "list_files") in inner.calls
    assert ("plan", 1) in inner.calls


def test_live_files_of_other_projects_and_dead_processes_are_ignored(tmp_path, config_home):
    project = tmp_path / "here"
    project.mkdir()
    folder = config_home / "live"
    folder.mkdir()
    base = {"title": "T", "mode": "Safe", "model": "m", "plan": [], "waiting": None}
    (folder / "mine.json").write_text(
        json.dumps({**base, "pid": os.getpid(), "workspace": str(project.resolve())}),
        encoding="utf-8",
    )
    (folder / "elsewhere.json").write_text(
        json.dumps({**base, "pid": os.getpid(), "workspace": "/somewhere/else"}),
        encoding="utf-8",
    )
    (folder / "gone.json").write_text(
        json.dumps({**base, "pid": 99999999, "workspace": str(project.resolve())}),
        encoding="utf-8",
    )
    runs = ScreenData(project).live()["runs"]
    assert len(runs) == 1
    assert runs[0]["title"] == "T"


def test_subagent_tasks_reach_the_page_and_are_redacted(tmp_path, config_home):
    project = tmp_path / "agents"
    project.mkdir()
    watch = LiveWatch(Recorder(), project)
    watch.begin("parallel", "Safe", "model")
    watch.tool_started(
        "delegate",
        {
            "tasks": [
                {"agent": "reviewer", "task": "Check the api_key=sk-ant-abcdefghijklmnop1234 path"},
                {"task": "x" * 300},
            ]
        },
    )
    run = ScreenData(project).live()["runs"][0]
    first, second = run["subagents"]
    assert first["name"] == "reviewer" and first["status"] == "running"
    assert "sk-ant-abcdefghijklmnop1234" not in first["task"]
    assert len(second["task"]) <= 120
    watch.tool_finished("delegate", {}, type("Out", (), {"failed": True})())
    run = ScreenData(project).live()["runs"][0]
    assert {agent["status"] for agent in run["subagents"]} == {"failed"}
    watch.end()


def test_plan_is_written_at_once_even_right_after_another_update(
    tmp_path, config_home, monkeypatch
):
    project = tmp_path / "quick"
    project.mkdir()
    watch = LiveWatch(Recorder(), project)
    watch.begin("quick", "Safe", "model")
    watch.tool_started("read_file", {"path": "a.py"})  # starts the throttle window
    watch.plan([{"step": "Read it", "status": "in_progress"}])
    document = json.loads(_live_files(config_home)[0].read_text(encoding="utf-8"))
    assert document["plan"] == [{"step": "Read it", "status": "in_progress"}]
    watch.end()


def test_live_text_is_cleaned_before_it_is_shown(tmp_path, config_home):
    project = tmp_path / "clean"
    project.mkdir()
    folder = config_home / "live"
    folder.mkdir()
    doc = {
        "pid": os.getpid(),
        "workspace": str(project.resolve()),
        "title": "\x1b[31mred\x07 <img src=x onerror=alert(1)>",
        "plan": [],
        "waiting": None,
    }
    (folder / "run.json").write_text(json.dumps(doc), encoding="utf-8")
    run = ScreenData(project).live()["runs"][0]
    assert "\x1b" not in run["title"] and "\x07" not in run["title"]
    assert "<img src=x onerror=alert(1)>" in run["title"]  # shown as data; the page escapes it


# ----- changes: a fixed number of programs, Git's own ids, no false changes ----


def _count_programs(monkeypatch, repo: Path) -> list:
    """Record every program started in the repository; an earlier test may still have a thread."""
    calls: list = []
    real_run = subprocess.run

    def counting(*args, **kwargs):
        if str(kwargs.get("cwd")) == str(repo):
            calls.append(args[0])
        return real_run(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", counting)
    return calls


def _commit_all(repo: Path, message: str = "commit") -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)


def test_unchanged_repository_starts_a_fixed_number_of_programs(tmp_path, monkeypatch):
    from anka.screen import changes as changes_module

    repo = tmp_path / "many"
    repo.mkdir()
    _git(repo, "init", "-q")
    for number in range(300):
        (repo / f"f{number:03}.txt").write_text(f"file {number}\n", encoding="utf-8")
    _commit_all(repo)
    hashed = []
    real_measure = changes_module._measure
    monkeypatch.setattr(
        changes_module, "_measure", lambda *a: hashed.append(a[0]) or real_measure(*a)
    )
    calls = _count_programs(monkeypatch, repo)
    first = ScreenData(repo).changes()
    first_count = len(calls)
    calls.clear()
    second = ScreenData(repo).changes()
    second_count = len(calls)
    assert first["files"] == [] and second["files"] == []
    assert first_count == second_count
    assert first_count <= 4  # repository, index, last commit, untracked files
    assert len(hashed) == 300  # the first refresh hashed every file once
    hashed.clear()
    ScreenData(repo).changes()
    assert hashed == []  # the second one takes the hashes from the cache


def test_overview_asks_only_whether_this_is_a_repository(tmp_path, monkeypatch):
    repo = tmp_path / "plain"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    _commit_all(repo)
    calls = _count_programs(monkeypatch, repo)
    overview = ScreenData(repo).overview()
    assert overview["is_git_repository"] is True
    assert len(calls) == 1


def test_crlf_checkout_is_not_a_change(tmp_path):
    repo = tmp_path / "crlf"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.txt").write_bytes(b"one\ntwo\n")
    _commit_all(repo)
    (repo / "a.txt").write_bytes(b"one\r\ntwo\r\n")  # the same text, other line ends
    assert ScreenData(repo).changes()["files"] == []
    (repo / "a.txt").write_bytes(b"one\r\nTWO\r\n")  # a real change is still shown
    shown = ScreenData(repo).changes()["files"]
    assert [item["path"] for item in shown] == ["a.txt"]
    assert shown[0]["additions"] == 1 and shown[0]["deletions"] == 1


def test_large_unchanged_file_and_link_are_not_changes(tmp_path):
    repo = tmp_path / "big"
    repo.mkdir()
    _git(repo, "init", "-q")
    big = b"0123456789abcdef" * (2_500_000 // 16)  # over the 2 MB a diff may show
    (repo / "big.dat").write_bytes(big)
    outside = tmp_path / "outside-target.txt"
    outside.write_text("OUTSIDE-TARGET\n", encoding="utf-8")
    os.symlink(outside, repo / "link.txt")
    _commit_all(repo)
    assert ScreenData(repo).changes()["files"] == []  # neither is a change
    (repo / "big.dat").write_bytes(big + b"!")
    shown = {item["path"]: item for item in ScreenData(repo).changes()["files"]}
    assert shown["big.dat"]["status"] == "modified"
    assert "too large" in shown["big.dat"]["diff_omitted"]
    assert "OUTSIDE-TARGET" not in json.dumps(shown)


def test_git_lfs_file_with_the_pointed_content_is_not_a_change(tmp_path):
    import hashlib

    repo = tmp_path / "lfs"
    repo.mkdir()
    _git(repo, "init", "-q")
    content = b"real model weights\n"
    digest = hashlib.sha256(content).hexdigest()
    pointer = (
        f"version https://git-lfs.github.com/spec/v1\noid sha256:{digest}\nsize {len(content)}\n"
    )
    (repo / "model.bin").write_text(pointer, encoding="utf-8")
    _commit_all(repo)
    (repo / "model.bin").write_bytes(content)  # what the checkout holds after git lfs pull
    assert ScreenData(repo).changes()["files"] == []
    (repo / "model.bin").write_bytes(content + b"changed\n")
    shown = ScreenData(repo).changes()["files"]
    assert [item["path"] for item in shown] == ["model.bin"]
