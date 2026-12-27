# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Keeping a page test is a change of the turn: approved, shown, and undone like a file's."""

import functools
import http.server
import threading

import pytest

from anka.agent import AgentEvents, pages
from anka.agent.events import Decision
from anka.agent.tools import Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore

BROWSER = pages.find_browser()
FORM = (
    "<!DOCTYPE html><html><head><title>Form</title></head><body>"
    '<label>Name <input id="name"></label>'
    "</body></html>"
)


class Allowing(AgentEvents):
    async def approve(self, request):
        return Decision(allowed=True)


def _serve(folder):
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(folder)),
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_passed_page_run_is_kept_as_a_change_the_user_can_undo(tmp_path, monkeypatch):
    # The first start of a browser took over 30 s on a loaded Windows machine of GitHub.
    monkeypatch.setattr(pages, "TIME_LIMIT", 120.0)
    (tmp_path / "form.html").write_text(FORM, encoding="utf-8")
    server = _serve(tmp_path)
    try:
        box = Toolbox(tmp_path, Allowing())
        box.browser = BROWSER
        turn = TurnContext("auto", CheckpointStore(tmp_path, tmp_path.parent / "state").begin("t"))
        address = f"http://127.0.0.1:{server.server_port}/form.html"
        outcome = await box._use_page(
            {
                "path": address,
                "keep_as": "form-test",
                "steps": [{"action": "type", "target": "Name", "text": "Ada"}],
            },
            turn,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert "Kept as .anka/plays/form-test.json" in outcome.content
    kept = tmp_path / ".anka" / "plays" / "form-test.json"
    assert kept.is_file() and '"Ada"' in kept.read_text(encoding="utf-8")
    # The change is in the turn's checkpoint, so /undo takes it back.
    assert ".anka/plays/form-test.json" in turn.checkpoint.changed


async def test_a_link_that_leads_out_of_the_project_keeps_nothing(tmp_path):
    project, outside = tmp_path / "project", tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    (project / ".anka").symlink_to(outside, target_is_directory=True)
    box = Toolbox(project, Allowing())
    turn = TurnContext("auto", CheckpointStore(project, tmp_path / "state").begin("t"))
    text = await box._keep_test("sneaky", "form.html", 800, [], turn)
    assert "Not kept as a test" in text
    assert list(outside.iterdir()) == []
