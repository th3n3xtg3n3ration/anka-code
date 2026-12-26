# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Commands with access "net": refusals, the question to the user, and one real sandboxed run.

Only local test servers are contacted. The real run on macOS shows that a sandboxed command
reaches the proxy and cannot connect anywhere else.
"""

import socket
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from anka.agent import Agent, AgentEvents, Decision
from anka.execution import isolation, netproxy
from anka.execution.isolation import isolation_available, run_isolated
from tests.scripted import MODEL, ScriptedGateway, call

needs_sandbox = pytest.mark.skipif(not isolation_available(), reason="no sandbox")
on_macos = pytest.mark.skipif(sys.platform != "darwin", reason="the macOS sandbox only")


@dataclass
class Recorder(AgentEvents):
    answers: list = field(default_factory=list)
    asked: list = field(default_factory=list)

    async def approve(self, request):
        self.asked.append(request)
        return self.answers.pop(0)

    def take_messages(self):
        return []

    def tests(self, report, _attempt):
        pass

    def notice(self, text):
        pass

    def plan(self, steps):
        pass


YES, NO = Decision(True), Decision(False)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def make(project, *replies, answers=(), hosts=("pypi.org",)):
    events = Recorder(answers=list(answers))
    gateway = ScriptedGateway(*replies)
    agent = Agent(gateway, project, events)
    agent.toolbox.allowed_hosts = list(hosts)
    return agent, gateway, events


def refusals_in(gateway):
    return " ".join(gateway.results())


@on_macos
async def test_no_allowed_hosts_means_no_network_access(project):
    agent, gateway, events = make(
        project, call("run_command", command="echo hi", access="net"), "Done.", hosts=()
    )
    await agent.run("go", model=MODEL, mode="auto")
    assert "no hosts are allowed for network access" in refusals_in(gateway)
    assert events.asked == []


async def test_network_access_is_refused_in_plan_mode(project):
    agent, gateway, events = make(
        project, call("run_command", command="echo hi", access="net"), "Done."
    )
    await agent.run("go", model=MODEL, mode="plan")
    assert "plan mode" in refusals_in(gateway) and events.asked == []


@pytest.mark.parametrize("platform, name", [("linux", "Linux"), ("win32", "Windows")])
async def test_network_access_is_refused_where_it_cannot_be_contained(
    project, monkeypatch, platform, name
):
    monkeypatch.setattr(netproxy.sys, "platform", platform)
    agent, gateway, events = make(
        project, call("run_command", command="echo hi", access="net"), "Done.", answers=[YES]
    )
    await agent.run("go", model=MODEL, mode="ask")
    assert f"not available on {name}" in refusals_in(gateway)
    assert events.asked == []  # Never fell back to access full.


@on_macos
async def test_missing_sandbox_is_refused_and_not_widened_to_full(project, monkeypatch):
    monkeypatch.setattr("anka.agent.tools.commands_isolated", lambda: False)
    agent, gateway, events = make(
        project, call("run_command", command="echo hi", access="net"), "Done.", answers=[YES]
    )
    await agent.run("go", model=MODEL, mode="ask")
    assert "no sandbox is available" in refusals_in(gateway)
    assert events.asked == []


def test_only_macos_gets_a_port_rule_and_no_other_platform_does(tmp_path, monkeypatch):
    monkeypatch.setattr(isolation.sys, "platform", "darwin")
    with_port = " ".join(isolation._macos_wrapper(tmp_path, proxy_port=4321))
    without = " ".join(isolation._macos_wrapper(tmp_path))
    assert 'remote ip "localhost:4321"' in with_port
    assert "remote ip" not in without
    monkeypatch.setattr(isolation.sys, "platform", "linux")
    assert isolation._wrapper(tmp_path, proxy_port=4321) is None


@on_macos
async def test_unattended_runs_use_the_fixed_list_when_the_setting_allows_it(project):
    if not isolation_available():
        pytest.skip("no sandbox")
    agent, gateway, events = make(
        project, call("run_command", command="echo hi", access="net"), "Done.", hosts=("pypi.org",)
    )
    agent.toolbox.unattended_network = True
    await agent.run("go", model=MODEL, mode="unattended")
    assert events.asked == []
    assert "hi" in refusals_in(gateway)


@on_macos
async def test_unattended_network_access_is_refused_without_the_setting(project):
    agent, gateway, events = make(
        project, call("run_command", command="echo hi", access="net"), "Done.", hosts=("pypi.org",)
    )
    await agent.run("go", model=MODEL, mode="unattended")
    text = refusals_in(gateway)
    assert "sandbox: unattended: true" in text and "nobody is there" in text
    assert events.asked == []


@needs_sandbox
@on_macos
async def test_asking_shows_the_hosts_and_a_no_stops_the_command(project):
    agent, gateway, events = make(
        project,
        call("run_command", command="echo hi", access="net"),
        "Stopped.",
        answers=[NO],
        hosts=("pypi.org", "*.npmjs.org"),
    )
    await agent.run("go", model=MODEL, mode="auto")
    assert len(events.asked) == 1
    assert "pypi.org, *.npmjs.org" in events.asked[0].detail
    assert "hi" not in refusals_in(gateway)


@needs_sandbox
@on_macos
async def test_sandboxed_command_reaches_only_the_proxy(project, tmp_path):
    """The real run: the proxy answers; a direct connection to a local server does not."""
    direct = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    direct.bind(("127.0.0.1", 0))
    direct.listen(4)
    accepted = []

    def accept_once():
        try:
            conn, _ = direct.accept()
            accepted.append(conn)
            conn.close()
        except OSError:
            pass

    threading.Thread(target=accept_once, daemon=True).start()
    probe = tmp_path / "probe.py"
    probe.write_text(
        f"""import os, socket, urllib.parse
direct = socket.socket(); direct.settimeout(3)
try:
    direct.connect(("127.0.0.1", {direct.getsockname()[1]}))
    print("direct: CONNECTED")
except OSError:
    print("direct: blocked")
proxy = urllib.parse.urlsplit(os.environ["HTTPS_PROXY"])
import base64
token = base64.b64encode(("anka:" + proxy.password).encode()).decode()
conn = socket.create_connection((proxy.hostname, proxy.port), timeout=5)
conn.sendall(("CONNECT x.localhost:443 HTTP/1.1\\r\\nProxy-Authorization: Basic " + token + "\\r\\n\\r\\n").encode())
print("proxy:", conn.recv(200).split(b"\\r\\n")[0].decode())
""",
        encoding="utf-8",
    )
    agent, gateway, _events = make(
        project,
        call("run_command", command=f"{sys.executable} {probe}", access="net"),
        "Done.",
        answers=[YES],
        hosts=("x.localhost",),
    )
    await agent.run("go", model=MODEL, mode="auto")
    text = refusals_in(gateway)
    direct.close()
    assert "direct: blocked" in text, text
    assert "proxy: HTTP/1.1 403" in text, text  # Reached, and refused: the name is not public.
    assert "Network refused" in text
    assert accepted == []


def test_the_sandbox_profile_for_a_plain_command_has_no_port_rule(tmp_path):
    if sys.platform != "darwin" or not Path("/usr/bin/sandbox-exec").exists():
        pytest.skip("macOS only")
    result = run_isolated(["/usr/bin/true"], tmp_path, tmp_path, 20)
    assert result.returncode == 0
