# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A page that use_page keeps open: it stays between calls, its question waits, and it ends cleanly.

A child Python that opened a page is killed with kill -9 (TerminateProcess on Windows): the browser
and its profile must still be gone, which is what the helper process is for.
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from anka.agent import AgentEvents, page_session, pages
from anka.agent.tools import Toolbox, TurnContext
from anka.conversation.tools import ToolError
from anka.execution.checkpoint import CheckpointStore

BROWSER = pages.find_browser()
ROOT = Path(__file__).resolve().parents[2]
CONFIRM = (
    "<!DOCTYPE html><html><head><title>Files</title></head><body>"
    '<button id="del" onclick="if (confirm(\'Delete it?\')) '
    "document.getElementById('msg').textContent = 'Deleted'\">Delete</button>"
    '<p id="msg"></p></body></html>'
)
CHILD = r"""
import json, sys, threading
from pathlib import Path
from anka.agent import pages
browser, page = sys.argv[1], sys.argv[2]
shown = pages.start_browser(browser, Path(page).as_uri(), 800, lambda p: True, threading.Event(), pages.Look())
print(json.dumps({"browser": shown.proc.pid, "profile": shown.profile}), flush=True)
threading.Event().wait()
"""


def _alive(pid):
    if os.name == "nt":
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True
        ).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_gone(pid, profile, limit=30.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if not _alive(pid) and not os.path.exists(profile):
            return True
        time.sleep(0.2)
    return False


@pytest.fixture
def page_file(tmp_path):
    path = tmp_path / "files.html"
    path.write_text(CONFIRM, encoding="utf-8")
    return path


def _turn(root):
    return TurnContext("auto", CheckpointStore(root, root.parent / "state").begin("test"))


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_a_killed_process_ends_its_browser_and_removes_the_profile(tmp_path, page_file):
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    child = subprocess.Popen(
        [sys.executable, "-c", CHILD, BROWSER, str(page_file)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env=env,
    )
    try:
        shown = json.loads(child.stdout.readline())
        assert _alive(shown["browser"])
        assert os.path.isdir(shown["profile"])
        # kill -9 on macOS and Linux; TerminateProcess on Windows, which runs no cleanup either.
        if os.name == "nt":
            child.kill()
        else:
            os.kill(child.pid, signal.SIGKILL)
        child.wait(timeout=10)
        assert _wait_gone(shown["browser"], shown["profile"]), {
            "browser alive": _alive(shown["browser"]),
            "profile left": [str(path) for path in Path(shown["profile"]).rglob("*")][:20],
        }
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_closing_the_page_ends_its_browser_and_removes_the_profile(page_file):
    session = page_session.PageSession(BROWSER, lambda p: True)
    session.open_page(page_file.as_uri(), 800)
    assert session.open and session.page is not None
    pid = session._shown.proc.pid
    profile = session._shown.profile
    session.close()
    session.close()  # Closing twice is fine.
    assert not session.open
    assert _wait_gone(pid, profile)


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_a_page_nobody_calls_for_ten_minutes_is_closed(page_file):
    session = page_session.PageSession(BROWSER, lambda p: True)
    session.idle_limit = 0.5
    session.open_page(page_file.as_uri(), 800)
    session.begin()
    session.finish()
    deadline = time.monotonic() + 15
    while session.open and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not session.open


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_question_waits_for_the_next_call_on_the_same_page(page_file):
    root = page_file.parent
    box = Toolbox(root, AgentEvents())
    box.browser = BROWSER
    first = await box._use_page(
        {"path": "files.html", "steps": [{"action": "click", "target": "Delete"}]},
        _turn(root),
    )
    assert 'The page asks "Delete it?". It waits' in first.content, first.content
    # A call without a path goes on in the same page: its first step answers the question. The time
    # of the first call is over by then: people and models think longer than a page may take.
    box._page_session.page.client.deadline = time.monotonic() - 1
    second = await box._use_page(
        {
            "steps": [
                {"action": "answer", "accept": True, "target": "Delete"},
                {"action": "expect", "expect": "text", "target": "Deleted"},
            ]
        },
        _turn(root),
    )
    assert "answered" in second.content and "Deleted" in second.content, second.content
    assert second.failed is False
    box.close()


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_call_without_a_path_needs_a_page_that_is_open(page_file):
    root = page_file.parent
    box = Toolbox(root, AgentEvents())
    box.browser = BROWSER
    with pytest.raises(ToolError, match="No page is open"):
        await box._use_page(
            {"steps": [{"action": "expect", "expect": "text", "target": "x"}]}, _turn(root)
        )
    await box._use_page(
        {
            "path": "files.html",
            "steps": [{"action": "expect", "expect": "text", "target": "Delete"}],
        },
        _turn(root),
    )
    assert box.close_page() is True
    assert box.close_page() is False
    box.close()


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_browser_that_ended_between_calls_is_said_and_can_be_opened_again(page_file):
    root = page_file.parent
    box = Toolbox(root, AgentEvents())
    box.browser = BROWSER
    look = {"action": "expect", "expect": "text", "target": "Delete"}
    await box._use_page({"path": "files.html", "steps": [look]}, _turn(root))
    proc = box._page_session._shown.proc
    proc.kill()
    proc.wait()
    lost = await box._use_page({"steps": [look]}, _turn(root))
    assert lost.failed, lost.content
    again = await box._use_page({"path": "files.html", "steps": [look]}, _turn(root))
    assert not again.failed, again.content
    box.close()


def test_close_the_page_is_a_plain_sentence_in_both_languages():
    from anka.cli import plain_words

    assert plain_words.pick("close the page")[0] == "page_close"
    assert plain_words.pick("sayfayı kapat")[0] == "page_close"
    assert plain_words.pick("close the page.")[0] == "page_close"
