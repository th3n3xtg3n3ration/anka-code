# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Starting a project's server: after the user's yes, shown in /programs, used again, and refused
where a program may not start. Same rules as start_program."""

import sys
import urllib.request
from pathlib import Path

import pytest

from anka.agent import Decision, site_server
from anka.agent.programs import Programs
from anka.agent.tools import Toolbox, TurnContext
from anka.execution.checkpoint import CheckpointStore
from tests.unit.test_agent import Recorder

YES, NO = Decision(True), Decision(False)
PYTHON = Path(sys.executable).as_posix()


def _turn(root, mode="auto"):
    return TurnContext(mode, CheckpointStore(root, root.parent / "state").begin("site"))


@pytest.fixture
def site(tmp_path):
    root = tmp_path / "site"
    root.mkdir()
    (root / "index.html").write_text("<h1>home</h1>", encoding="utf-8")
    return root


async def _start(root, plan, answers, mode="auto"):
    events = Recorder(answers=list(answers))
    programs = Programs(root)
    toolbox = Toolbox(root, events, programs=programs)
    try:
        return await toolbox.start_site(_turn(root, mode), plan), events, toolbox, programs
    except BaseException:
        programs.close()
        raise


async def test_a_folder_of_pages_is_served_after_a_yes_and_shown_in_programs(site):
    plan = site_server.find(site)
    (item, url), events, toolbox, programs = await _start(site, plan, [YES])
    try:
        assert [asked.kind for asked in events.asked] == ["server"]
        assert events.asked[0].title == "Start this server?"
        assert item in programs.running() and url.startswith("http://127.0.0.1:")
        with urllib.request.urlopen(url + "/index.html", timeout=5) as reply:
            assert b"home" in reply.read()
        # A server that runs is used again: no second question.
        again, _url = await toolbox.start_site(_turn(site), plan)
        assert again is item and len(events.asked) == 1
    finally:
        programs.close()


async def test_a_declined_server_does_not_start(site):
    plan = site_server.find(site)
    (outcome, reason), _events, _toolbox, programs = await _start(site, plan, [NO])
    assert outcome is None and reason  # The user's no, in words for the model.
    assert not programs.all


@pytest.mark.parametrize("mode, reason", [("plan", "plan mode"), ("unattended", "nobody")])
async def test_nothing_starts_in_a_mode_that_may_not_start_programs(site, mode, reason):
    plan = site_server.find(site)
    (outcome, why), events, _toolbox, programs = await _start(site, plan, [], mode=mode)
    assert outcome is None and reason in why
    assert not events.asked and not programs.all


async def test_a_program_gets_its_port_and_its_address_is_waited_for(tmp_path):
    if sys.platform == "win32":
        pytest.skip("the test uses the shell's $PORT")
    port = site_server.free_port(0)
    plan = site_server.Plan(
        "npm",
        f"{PYTHON} -m http.server $PORT --bind 127.0.0.1",
        port,
        "",
        "a test server",
    )
    (item, url), events, _toolbox, programs = await _start(tmp_path, plan, [YES])
    try:
        assert url == f"http://127.0.0.1:{port}"
        assert item.running
    finally:
        programs.close()
    assert site_server.answers(url, seconds=0.5) is False


async def test_a_server_that_ends_at_once_is_not_called_up(tmp_path):
    plan = site_server.Plan("npm", f"{PYTHON} -c 'import sys; sys.exit(3)'", None, "", "broken")
    (outcome, why), _events, _toolbox, programs = await _start(tmp_path, plan, [YES])
    assert outcome is None and "did not answer" in why
    assert not any(item.running for item in programs.all)


async def test_the_digest_of_the_script_is_the_rule_a_yes_is_kept_by(site):
    plan = site_server.find(site)
    rule = f"program:site:{plan.digest(site)}"
    events = Recorder(answers=[Decision(True, always=True, span="")])
    programs = Programs(site)
    toolbox = Toolbox(site, events, programs=programs)
    try:
        (item, _url) = await toolbox.start_site(_turn(site), plan)
        assert item is not None
        assert toolbox.permissions.allows(rule)
    finally:
        programs.close()
