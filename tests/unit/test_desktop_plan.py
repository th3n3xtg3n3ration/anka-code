# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
# ruff: noqa: F811  (the fixtures are shared with the desktop tests)
"""A plan in the window and in the editors: a comment makes it again, a go carries it out.

The real Api and a real `anka acp` child with a scripted model, as in test_desktop_questions.
The same rule as in the console: the go holds for the plan shown, and a mode change drops it.
"""

from __future__ import annotations

import sys

import pytest

from anka.desktop.api import Api
from tests.unit.test_desktop import REPO, finished, start_conversation, texts  # noqa: F401
from tests.unit.test_desktop import collect as collect_events
from tests.unit.test_desktop_questions import (  # noqa: F401
    last_request_count,
    project,
    recording_engine,
)

PLAN = "1. read cart.py\n2. keep the old name\n3. test it\n"
REVISED = "1. read cart.py\n2. rename it instead\n3. test it\n"


def collect(api, done, limit=4):
    """A missing event is reported in about a minute, not after twenty polls of the window."""
    return collect_events(api, done, limit)


def plan_ready(events):
    return any(item["type"] == "planned" for item in events)


def ready_after_plan(api, conversation, text):
    assert api.call("send", {"conversation": conversation, "text": text}) == {"ok": True}
    events = collect(api, lambda seen: finished(seen) and plan_ready(seen))
    return events


def make(project, tmp_path, *replies):
    dump = tmp_path / "requests.txt"
    return Api(folder=project, command=recording_engine(dump, *replies)), dump


def texts_of(events, kind="said"):
    return [item["text"] for item in events if item["type"] == kind and "text" in item]


def test_a_finished_plan_turn_tells_the_window_the_plan_waits(project, tmp_path):
    api, _dump = make(project, tmp_path, PLAN)
    try:
        conversation = start_conversation(api, project)
        assert api.call("set_mode", {"conversation": conversation, "mode": "plan"})["ok"]
        events = ready_after_plan(api, conversation, "fix total")
        assert plan_ready(events) and any("keep the old name" in text for text in texts_of(events))
    finally:
        api._shutdown()


def test_a_comment_makes_the_plan_again_and_the_go_carries_it_out(project, tmp_path):
    api, dump = make(project, tmp_path, PLAN, REVISED, "Done, the name is changed.")
    try:
        conversation = start_conversation(api, project)
        api.call("set_mode", {"conversation": conversation, "mode": "plan"})
        ready_after_plan(api, conversation, "fix total")
        again = ready_after_plan(api, conversation, "2: rename it instead")
        assert any("rename it instead" in text for text in texts_of(again))
        assert 'Step 2: "rename it instead"' in dump.read_text(encoding="utf-8")
        assert api.call("send", {"conversation": conversation, "text": "go"}) == {"ok": True}
        events = collect(api, finished)
        assert any(item["type"] == "mode" and item["mode"] == "ask" for item in events)
        assert any("Done, the name" in text for text in texts_of(events))
        assert last_request_count(dump, "Carry out the plan.") == 1
    finally:
        api._shutdown()


@pytest.mark.parametrize("word", ["go", "Go", "başla", "uygula"])
def test_each_go_word_carries_the_plan_out_in_the_mode_before(project, tmp_path, word):
    api, dump = make(project, tmp_path, PLAN, "Done.")
    try:
        conversation = start_conversation(api, project)
        api.call("set_mode", {"conversation": conversation, "mode": "auto"})
        api.call("set_mode", {"conversation": conversation, "mode": "plan"})
        ready_after_plan(api, conversation, "fix total")
        assert api.call("send", {"conversation": conversation, "text": word}) == {"ok": True}
        events = collect(api, finished)
        assert any(item["type"] == "mode" and item["mode"] == "auto" for item in events)
        assert last_request_count(dump, "Carry out the plan.") == 1
    finally:
        api._shutdown()


def test_a_mode_change_drops_the_plan_so_go_is_only_a_sentence(project, tmp_path):
    api, dump = make(project, tmp_path, PLAN, "Sure.")
    try:
        conversation = start_conversation(api, project)
        api.call("set_mode", {"conversation": conversation, "mode": "plan"})
        ready_after_plan(api, conversation, "fix total")
        assert api.call("set_mode", {"conversation": conversation, "mode": "ask"})["ok"]
        assert api.call("send", {"conversation": conversation, "text": "go"}) == {"ok": True}
        collect(api, finished)
        assert last_request_count(dump, "Carry out the plan.") == 0
        assert last_request_count(dump, "go") >= 1
    finally:
        api._shutdown()


def test_a_comment_on_a_step_that_is_not_there_is_refused(project, tmp_path):
    api, dump = make(project, tmp_path, PLAN)
    try:
        conversation = start_conversation(api, project)
        api.call("set_mode", {"conversation": conversation, "mode": "plan"})
        ready_after_plan(api, conversation, "fix total")
        assert api.call("send", {"conversation": conversation, "text": "9: nope"}) == {"ok": True}
        events = collect(api, lambda seen: any(item["type"] == "failed" for item in seen))
        failed = next(item for item in events if item["type"] == "failed")
        assert "There is no step 9" in failed["error"]
        assert "nope" not in (dump.read_text(encoding="utf-8") if dump.exists() else "")
    finally:
        api._shutdown()


def test_a_go_that_does_not_hold_for_the_plan_carries_nothing_out(project, tmp_path):
    """The engine child is told that no go holds, so the check after the go is what refuses."""
    dump = tmp_path / "requests.txt"
    script = (
        "import sys\n"
        f"sys.path.insert(0, {str(REPO)!r})\n"
        "from anka.cli import acp\n"
        "from anka.agent import plan_comments\n"
        "plan_comments.OpenPlan.approve = lambda self: None\n"
        "from tests.scripted import MODEL, ScriptedGateway\n"
        "from tests.unit.test_desktop_questions import recording_engine\n"
        f"replies = {[PLAN, 'Done.']!r}\n"
        "acp.serve(lambda _root: ScriptedGateway(*replies), lambda: MODEL)\n"
    )
    api = Api(folder=project, command=[sys.executable, "-c", script])
    try:
        conversation = start_conversation(api, project)
        api.call("set_mode", {"conversation": conversation, "mode": "plan"})
        ready_after_plan(api, conversation, "fix total")
        assert api.call("send", {"conversation": conversation, "text": "go"}) == {"ok": True}
        events = collect(api, lambda seen: any(item["type"] == "failed" for item in seen))
        failed = next(item for item in events if item["type"] == "failed")
        assert "changed after your go" in failed["error"]
        assert "Carry out the plan." not in (
            dump.read_text(encoding="utf-8") if dump.exists() else ""
        )
    finally:
        api._shutdown()
