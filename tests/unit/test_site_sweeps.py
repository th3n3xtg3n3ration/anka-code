# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The site check's look is made after a change, never at the start of a question: sweeps are counted."""

import asyncio
from types import SimpleNamespace

import pytest

from anka.agent import site_check
from anka.agent.engine import Agent
from anka.agent.tools import Toolbox, TurnContext


@pytest.fixture
def isolated_config(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    return tmp_path / "config"


class Counter:
    def __init__(self, monkeypatch, report):
        self.calls = 0
        self.report = report

        def sweep(*args, **kwargs):
            self.calls += 1
            return self.report

        monkeypatch.setattr(site_check, "sweep", sweep)


def _toolbox(root, programs):
    toolbox = Toolbox.__new__(Toolbox)
    toolbox.root_path = root
    toolbox.browser = "/usr/bin/true"
    toolbox.programs = programs
    toolbox.site_memory, toolbox.site_memory_known = {}, False
    return toolbox


def _running(root):
    item = SimpleNamespace(
        running=True, site_root=str(root), site_kind="static", site_url="http://127.0.0.1:9"
    )
    return SimpleNamespace(all=[item])


def _report(*problems):
    report = site_check.Report(status="ok", checked=["index.html"], presses=1)
    for text in problems:
        report.add("index.html", site_check.WIDE, "", text)
    return report


def test_a_question_starts_no_look_and_knows_no_before(monkeypatch, tmp_path, isolated_config):
    (tmp_path / "index.html").write_text("<h1>x</h1>")
    counter = Counter(monkeypatch, _report())
    toolbox = _toolbox(tmp_path, _running(tmp_path))
    state = asyncio.run(Agent._site_begin(SimpleNamespace(toolbox=toolbox)))
    assert counter.calls == 0
    assert state["known"] is False and state["before"] == set()


def test_after_a_change_one_look_is_made_and_the_next_question_uses_it(
    monkeypatch, tmp_path, isolated_config
):
    (tmp_path / "index.html").write_text("<h1>x</h1>")
    counter = Counter(monkeypatch, _report("pressed; script error: boom (app.js:2)"))
    toolbox = _toolbox(tmp_path, _running(tmp_path))
    turn = TurnContext("auto", SimpleNamespace(changed=set()))
    report = asyncio.run(toolbox.check_site(turn, ["index.html"]))
    assert counter.calls == 1 and report.problems
    # The next question: no look again, and the problems of the last look are the "before".
    state = asyncio.run(Agent._site_begin(SimpleNamespace(toolbox=toolbox)))
    assert counter.calls == 1
    assert state["known"] is True and len(state["before"]) == 1


def test_a_new_server_forgets_what_the_old_one_showed(tmp_path):
    toolbox = _toolbox(tmp_path, _running(tmp_path))
    toolbox._site_remember(_report("pressed; script error: boom (app.js:2)"))
    assert toolbox.site_problem_keys()
    toolbox.site_memory, toolbox.site_memory_known = {}, False  # What start_site does.
    assert toolbox.site_problem_keys() is None
