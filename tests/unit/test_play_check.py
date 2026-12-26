# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""use_page in the agent: offered with a browser and pages, and one check after a page changed."""

import subprocess

import pytest

from anka.agent import pages
from anka.agent.engine import PLAY_NOTE
from anka.agent.prompts import PAGE_NOTE
from tests.scripted import MODEL, call
from tests.unit.test_agent import make

BROWSER = pages.find_browser()
FORM = (
    "<!DOCTYPE html><html><head><title>Form</title></head><body>"
    "<button onclick=\"document.body.insertAdjacentText('beforeend', 'Saved')\">Save</button>"
    "</body></html>"
)
EXPECT_SAVE = [
    {"action": "click", "target": "Save"},
    {"action": "expect", "expect": "text", "target": "Saved"},
]


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "index.html").write_text("<p>hi</p>", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def _names(agent):
    return [spec["name"] for spec in agent.toolbox.specs]


def test_the_tool_and_its_note_come_with_a_browser_and_pages_only(project):
    agent, _gateway, _events = make(project, "Done.")
    assert "use_page" not in _names(agent)
    agent.toolbox.browser = "/bin/sh"
    assert "use_page" in _names(agent)
    assert "use_page" in PAGE_NOTE


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_request_that_says_what_happens_is_played_after_a_page_changed(project):
    agent, gateway, _events = make(
        project,
        call("write_file", path="form.html", content=FORM),
        "Written.",
        call("use_page", path="form.html", steps=EXPECT_SAVE),
        "Played it.",
    )
    agent.toolbox.browser = BROWSER
    report = await agent.run(
        "When I click Save, the word Saved appears on the page.", model=MODEL, mode="auto"
    )
    assert len(gateway.requests) == 4
    assert PLAY_NOTE in [item.content for item in gateway.requests[2].messages]
    assert agent.toolbox.page_plays == 1
    assert report.text == "Played it."


async def test_a_request_without_an_act_is_not_played(project):
    agent, gateway, _events = make(
        project, call("write_file", path="form.html", content=FORM), "Done."
    )
    agent.toolbox.browser = "/bin/sh"
    await agent.run("Make a form page with a title.", model=MODEL, mode="auto")
    assert len(gateway.requests) == 2
    assert all(PLAY_NOTE not in [item.content for item in req.messages] for req in gateway.requests)


async def test_a_plan_run_is_not_asked_to_play(project):
    agent, gateway, _events = make(project, "Planned.")
    agent.toolbox.browser = "/bin/sh"
    await agent.run("When I click Save, Saved appears.", model=MODEL, mode="plan")
    assert all(PLAY_NOTE not in [item.content for item in req.messages] for req in gateway.requests)


BROKEN = "<!DOCTYPE html><html><body><button>Save</button></body></html>"


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_kept_test_that_fails_after_a_change_goes_back_to_the_model(project):
    from anka.agent import play

    play.save(
        project,
        "saving",
        "form.html",
        800,
        play.parse(
            [
                {"action": "click", "target": "Save"},
                {"action": "expect", "expect": "text", "target": "Saved"},
            ]
        ),
    )
    agent, gateway, _events = make(
        project,
        call("write_file", path="form.html", content=BROKEN),
        "Written.",
        call("write_file", path="form.html", content=FORM),
        "Fixed.",
    )
    agent.toolbox.browser = BROWSER
    await agent.run("Add a Save button to the form.", model=MODEL, mode="auto")
    assert len(gateway.requests) == 4
    repair = [item.content for item in gateway.requests[2].messages]
    assert any(
        "The kept page tests fail after your change" in text and "saving:" in text
        for text in repair
    )
    results = await agent.toolbox.run_kept_tests()
    assert [(item.name, item.status) for item in results] == [("saving", "passed")]
