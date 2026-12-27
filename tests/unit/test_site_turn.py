# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A turn that changes a web page: the site check runs by itself, and its one problem goes back to
the model, which repairs it; the repaired page passes. Real browser, scripted model."""

import pytest

from anka.agent import Decision, pages
from anka.agent.programs import Programs
from tests.scripted import MODEL, call
from tests.unit.test_agent import make

BROWSER = pages.find_browser()
YES = Decision(True)
BROKEN = (
    "<!doctype html><html><head><meta name='viewport' content='width=device-width'></head>"
    "<body><h1>Shop</h1><script>throw new Error('planted failure');</script></body></html>"
)
FIXED = (
    "<!doctype html><html><head><meta name='viewport' content='width=device-width'></head>"
    "<body><h1>Shop</h1></body></html>"
)


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_the_site_check_sends_its_problem_back_and_the_repair_passes(tmp_path):
    programs = Programs(tmp_path)
    agent, gateway, events = make(
        tmp_path,
        call("write_file", path="index.html", content=BROKEN),
        "Done.",
        call("write_file", path="index.html", content=FIXED),
        "Fixed.",
        answers=[YES],
        programs=programs,
    )
    agent.toolbox.browser = BROWSER
    try:
        report = await agent.run("make a shop page", model=MODEL, mode="auto")
    finally:
        programs.close()
    assert report.status == "done"
    # The one line for the person, and the problem for the model, with its place in the project.
    assert any(
        note.startswith("Site checked:") and "0 problems" not in note for note in events.notes
    )
    assert "planted failure" in repr(agent.messages)  # The problem went back to the model.
    # The second check found the repaired page without problems: no third round.
    assert any(
        note.startswith("Site checked: 1 pages, 0 buttons, 0 problems") for note in events.notes
    )
    assert report.site_check["problems"] == []
