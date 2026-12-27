# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Views a tool server offers: shown only after a yes for that page, never sent to the model."""

import sys
from pathlib import Path

import pytest

from anka.agent import mcp_views
from anka.agent.events import AgentEvents, Decision
from anka.agent.mcp import McpError, McpHub
from anka.agent.tools import Toolbox
from anka.cli.config.manager import McpServerConfig
from tests.unit.test_folder_rights import Answers as _Answers  # noqa: F401
from tests.unit.test_folder_rights import turn_for

SERVER = str(Path(__file__).parent.parent / "mcp_server.py")


class Yes(AgentEvents):
    def __init__(self):
        self.asked = []

    async def approve(self, request):
        self.asked.append(request)
        return Decision(True)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    root = tmp_path / "shop"
    root.mkdir()
    return root


async def started(project, *flags):
    config = McpServerConfig(command=sys.executable, args=[SERVER, *flags])
    hub = McpHub({"s": config}, project)
    assert await hub.start() == []
    return hub


async def test_the_view_of_a_tool_is_known_from_its_listing(project):
    hub = await started(project, "views")
    chart = hub.find("mcp__s__chart")
    assert chart is not None and chart.view == "ui://chart/view"
    assert (await hub.server("s").read_view("ui://chart/view")).startswith("<p id='out'>")
    await hub.close()


async def test_a_view_that_is_too_large_is_refused(project, monkeypatch):
    monkeypatch.setattr(mcp_views, "MAX_VIEW_BYTES", 10)
    hub = await started(project, "views")
    with pytest.raises(McpError, match="too large"):
        await hub.server("s").read_view("ui://chart/view")
    await hub.close()


async def test_nothing_is_shown_before_a_yes(project):
    hub = await started(project, "views")
    box = Toolbox(project, Yes())
    box.mcp = hub
    assert await box._view_for(hub.find("mcp__s__chart"), turn_for(project)) == ""
    await hub.close()


async def test_a_yes_shows_the_page_and_the_model_gets_only_the_text(project):
    hub = await started(project, "views")
    hub.ask_view = lambda server, html: _yes(server, html)
    box = Toolbox(project, Yes())
    box.mcp = hub
    outcome = await box.call({"name": "mcp__s__chart", "arguments": {}}, turn_for(project))
    assert "the chart has 3 bars" in outcome.content
    assert "<script>" not in outcome.content and "drawn" not in outcome.content
    assert outcome.view.startswith("<p id='out'>")
    assert outcome.view_server == "s"
    await hub.close()


async def _yes(server, html):
    return True


async def test_a_changed_page_asks_again(project):
    html = "<p>one</p>"
    mcp_views.allow(project, "s", html)
    assert mcp_views.approved(project, "s", html)
    assert not mcp_views.approved(project, "s", "<p>two</p>")
    assert not mcp_views.approved(project, "other", html)


async def test_no_one_is_asked_in_an_unattended_run(project):
    from anka.agent.tools import UNATTENDED

    hub = await started(project, "views")
    asked = []

    async def ask(server, html):
        asked.append(server)
        return True

    hub.ask_view = ask
    box = Toolbox(project, Yes())
    box.mcp = hub
    turn = turn_for(project)
    turn.mode = UNATTENDED
    assert await box._view_for(hub.find("mcp__s__chart"), turn) == ""
    assert asked == []
    await hub.close()


def test_the_page_is_framed_with_a_policy_that_allows_no_network():
    document = mcp_views.document("<p>x</p>")
    assert "default-src 'none'" in document and "connect-src" not in document
    assert "script-src 'unsafe-inline'" in document
    assert "<p>x</p>" in document and document.index("Content-Security-Policy") < document.index(
        "<p>"
    )


def test_the_window_gets_the_page_only_from_the_anka_extension():
    from anka.desktop.api import _view_of

    update = {"sessionUpdate": "tool_call_update", "content": []}
    assert _view_of(update) is None
    update["_meta"] = {"anka": {"view": {"server": "s", "html": "<p>x</p>"}}}
    assert _view_of(update) == {"server": "s", "html": "<p>x</p>"}
    update["_meta"] = {"anka": {"view": {"server": "s", "html": 5}}}
    assert _view_of(update) is None


def test_the_page_opens_in_its_own_window_and_is_not_in_the_step():
    script = (Path(__file__).parent.parent.parent / "anka/desktop/page/app.js").read_text(
        encoding="utf-8"
    )
    # The main page's policy blocks a frame of its own, so the page never goes into that page.
    # The one frame is the split's: Anka's own page again, never a page of a server or an answer.
    assert script.count("srcdoc =") == 1 and "frame.srcdoc = answer.html" in script
    assert "view-frame" not in script
    assert "allow-same-origin" not in script and "window.pywebview" in script
    assert "call('open_view'" in script


async def test_the_approval_of_a_project_server_says_it_runs_in_the_sandbox(project):
    from anka.execution.isolation import guest_available

    if not guest_available():
        pytest.skip("the sandbox is not available here")
    import json
    import shutil

    from anka.agent import project_servers

    shutil.copy(SERVER, project / "server.py")
    (project / project_servers.FILE).write_text(
        json.dumps({"mcpServers": {"s": {"command": "python3", "args": ["./server.py", "views"]}}}),
        encoding="utf-8",
    )
    proposal = project_servers.read(project)
    project_servers.approve(project, proposal.digest)
    hub = McpHub(project_servers.merged(project, ()), project)
    assert await hub.start() == []
    events = Yes()
    box = Toolbox(project, events)
    box.mcp = hub
    await box.call({"name": "mcp__s__chart", "arguments": {}}, turn_for(project))
    assert events.asked and events.asked[0].where.startswith("In the sandbox")
    await hub.close()
