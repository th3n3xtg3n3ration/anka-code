# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Kept page tests in a turn: which run, what they say, and that they run once a turn ends."""

import functools
import http.server
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from anka.agent import AgentEvents, pages, play, point
from anka.agent.tools import Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore
from tests.unit.test_play_check import BROWSER, FORM

CLICK_SAVE = [
    {"action": "click", "target": "Save"},
    {"action": "expect", "expect": "text", "target": "Saved"},
]


class Recording(AgentEvents):
    def __init__(self):
        self.shown = []

    def kept_tests(self, results):
        self.shown.append(list(results))


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "form.html").write_text(FORM, encoding="utf-8")
    return root


def _turn(root, mode="auto"):
    return TurnContext(mode, CheckpointStore(root, root.parent / "state").begin("test"))


def _from_another_copy(root, name):
    """A test as another copy of the project would have it: the file is there, not saved here."""
    body = {
        "page": "form.html",
        "width": 800,
        "steps": [play._record(x) for x in play.parse(CLICK_SAVE)],
    }
    play._write(root / ".anka" / "plays" / f"{name}.json", body)


def test_a_test_from_another_copy_waits_until_the_user_runs_it_by_hand(project):
    _from_another_copy(project, "from-elsewhere")
    saved = play.load(project, "from-elsewhere")
    why = play.not_run(project, saved, server=True)
    assert "another copy" in why and "anka play" in why
    play.agree(project, ["from-elsewhere"])
    assert play.not_run(project, saved, server=True) == ""


def test_a_test_whose_file_was_changed_since_it_was_saved_is_not_trusted(project):
    play.save(project, "edited", "form.html", 800, play.parse(CLICK_SAVE))
    saved = play.load(project, "edited")
    assert play.not_run(project, saved, server=False) == ""
    path = project / ".anka" / "plays" / "edited.json"
    path.write_text(path.read_text(encoding="utf-8").replace("Save", "Delete"), encoding="utf-8")
    assert "another copy" in play.not_run(project, play.load(project, "edited"), server=False)


def test_a_page_on_this_computer_needs_the_project_server_to_run(project):
    play.save(project, "dev", "http://localhost:8123/form.html", 800, play.parse(CLICK_SAVE))
    saved = play.load(project, "dev")
    assert play.not_run(project, saved, server=False) == "no server"
    assert play.not_run(project, saved, server=True) == ""


def test_an_address_that_is_not_on_this_computer_never_runs(project):
    play.save(project, "outside", "https://example.com/form.html", 800, play.parse(CLICK_SAVE))
    assert (
        play.not_run(project, play.load(project, "outside"), server=True) == "not on this computer"
    )


async def test_the_kept_results_come_as_shown_text_and_with_their_reasons(project):
    play.save(project, "dev", "http://localhost:8123/form.html", 800, play.parse(CLICK_SAVE))
    box = Toolbox(project, Recording())
    box.browser = "/bin/sh"
    results = await box.run_kept_tests()
    assert [(item.name, item.status, item.shown()) for item in results] == [
        ("dev", "not run", "no server")
    ]
    box.programs = SimpleNamespace(running=lambda: [object()])
    results = await box.run_kept_tests()
    assert results[0].status == "failed"  # Run now: the page is not on localhost here.
    assert results[0].as_dict()["status"] == "failed"


def test_the_english_is_kept_for_the_model_and_the_person_sees_the_translation(monkeypatch):
    from anka.cli import language

    monkeypatch.setattr(language._Current, "code", "tr")
    said = play.Step(action="click", target="Save").said()
    assert said == "click Save" and isinstance(said, str)  # What the model reads: English.
    assert said.shown() == "Save öğesine tıkla"
    assert play.Say("no server").shown() == "sunucu yok"


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
async def test_a_turn_that_changed_a_page_shows_the_kept_results_once(project):
    from tests.scripted import MODEL, call
    from tests.unit.test_agent import make

    play.save(project, "saving", "form.html", 800, play.parse(CLICK_SAVE))
    agent, gateway, events = make(
        project,
        call("write_file", path="other.html", content="<p>x</p>"),
        "Written.",
    )
    agent.toolbox.browser = BROWSER
    runs = []
    original = agent.toolbox.run_kept_tests

    async def counted():
        runs.append(1)
        return await original()

    agent.toolbox.run_kept_tests = counted
    report = await agent.run("Add a page.", model=MODEL, mode="auto")
    assert len(runs) == 1
    assert report.text == "Written."


class Counting(http.server.SimpleHTTPRequestHandler):
    """A page of this computer that counts what reaches it; /go redirects to another one."""

    hits: list = []

    def do_GET(self):
        Counting.hits.append(self.path)
        if self.path == "/go":
            self.send_response(302)
            self.send_header("Location", self.server.elsewhere)
            self.end_headers()
            return
        super().do_GET()

    def log_message(self, *args):
        pass


def _serve(directory, elsewhere):
    handler = functools.partial(Counting, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.elsewhere = elsewhere
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
def test_a_page_cannot_reach_another_address_by_a_redirect_or_a_link(project):
    other = _serve(project, elsewhere="")
    address = f"http://127.0.0.1:{other.server_port}/secret.html"
    (project / "secret.html").write_text("<p>secret</p>", encoding="utf-8")
    (project / "redirect.html").write_text("<p>x</p>", encoding="utf-8")
    mover = _serve(project, elsewhere=address)
    start = f"http://127.0.0.1:{mover.server_port}/go"
    link = f'<a href="{address}">Go</a>'
    (project / "link.html").write_text(f"<p>{link}</p>", encoding="utf-8")
    try:
        Counting.hits.clear()
        report = play.perform(
            BROWSER,
            start,
            800,
            point.project_inside(project),
            play.parse([{"action": "picture"}]),
            {},
            threading.Event(),
        )
        assert "/secret.html" not in Counting.hits
        steps = play.parse([{"action": "click", "target": "Go"}])
        Counting.hits.clear()
        report = play.perform(
            BROWSER,
            f"http://127.0.0.1:{mover.server_port}/link.html",
            800,
            point.project_inside(project),
            steps,
            {},
            threading.Event(),
        )
        assert "/secret.html" not in Counting.hits
        text = play.render(report, 800)[0]
        assert "other service of this computer" in text
    finally:
        other.shutdown()
        mover.shutdown()


def _browsers_in(folder):
    listing = subprocess.run(
        ["ps", "-axww", "-o", "command"], capture_output=True, text=True
    ).stdout
    return str(folder) in listing


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
@pytest.mark.skipif(sys.platform == "win32", reason="the browser's process list is read with ps")
def test_a_killed_anka_leaves_no_browser_behind(project, tmp_path):
    held = tmp_path / "held"
    held.mkdir()
    code = (
        "import sys, tempfile, threading, time\n"
        "tempfile.tempdir = sys.argv[3]\n"
        "from anka.agent import pages\n"
        "with pages.open_page(sys.argv[1], sys.argv[2], 800, lambda path: True, "
        "threading.Event(), pages.Look()):\n"
        "    print('open', flush=True)\n"
        "    time.sleep(60)\n"
    )
    page = (project / "form.html").as_uri()
    process = subprocess.Popen(
        [sys.executable, "-c", code, BROWSER, page, str(held)],
        stdout=subprocess.PIPE,
    )
    assert process.stdout.readline().strip() == b"open"
    assert _browsers_in(held)
    process.kill()
    process.wait()
    process.stdout.close()
    until = time.monotonic() + 20
    while time.monotonic() < until and (_browsers_in(held) or list(held.glob("anka-look-*"))):
        time.sleep(0.2)
    assert not _browsers_in(held)
    assert not list(held.glob("anka-look-*"))


@pytest.mark.skipif(BROWSER is None, reason="no Chrome, Chromium or Edge installed here")
@pytest.mark.skipif(sys.platform == "win32", reason="the browser's process list is read with ps")
def test_a_cancelled_run_leaves_no_browser_behind(project, tmp_path, monkeypatch):
    held = tmp_path / "held"
    held.mkdir()
    monkeypatch.setattr(pages.tempfile, "tempdir", str(held))
    server = _serve(project, elsewhere="")
    stop = threading.Event()
    timer = threading.Timer(1.5, stop.set)
    timer.start()
    try:
        started = time.monotonic()
        play.perform(
            BROWSER,
            f"http://127.0.0.1:{server.server_port}/form.html",
            800,
            point.project_inside(project),
            play.parse([{"action": "wait_for", "text": "never shown here"}]),
            {},
            stop,
        )
        assert time.monotonic() - started < pages.TIME_LIMIT
    finally:
        timer.cancel()
        server.shutdown()
    assert not _browsers_in(held)


def test_the_unattended_result_says_what_the_kept_tests_came_to():
    from anka.execution.autonomous import TaskOutcome

    outcome = TaskOutcome(status="applied", kept_tests=[{"name": "dev", "status": "not run"}])
    assert outcome.to_dict()["kept_tests"] == [{"name": "dev", "status": "not run"}]
    assert TaskOutcome(status="applied").to_dict()["kept_tests"] == []
