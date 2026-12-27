# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A text typed while Anka waits for an answer: the question is answered no, and the text goes once.

The real Api, a real `anka acp` child and a scripted model; the page's queue is the only part in between.
"""

from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace

import pytest

from anka.cli import acp, update
from anka.desktop import api as api_module
from anka.desktop.api import Api
from tests.unit.test_agent import needs_sandbox
from tests.unit.test_desktop import EDIT, REPO, approval, collect, finished, start_conversation


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.email=t@example.com",
            "-c",
            "user.name=t",
            "commit",
            "-q",
            "-m",
            "start",
        ],
        cwd=root,
        check=True,
    )
    return root


def recording_engine(dump, *replies):
    script = (
        "import sys\n"
        f"sys.path.insert(0, {str(REPO)!r})\n"
        "from anka.cli import acp\n"
        "from tests.scripted import MODEL, ScriptedGateway\n"
        "class Recording(ScriptedGateway):\n"
        "    async def execute_request(self, request):\n"
        f"        open({str(dump)!r}, 'a', encoding='utf-8').write(repr(request) + '\\n')\n"
        "        return await super().execute_request(request)\n"
        f"replies = {list(replies)!r}\n"
        "acp.serve(lambda _root: Recording(*replies), lambda: MODEL)\n"
    )
    return [sys.executable, "-c", script]


def last_request_count(dump, text):
    """Each request carries the whole talk so far, and a message is kept as its content and as
    metadata: a text sent once is one message, so its content is in the last request once."""
    lines = dump.read_text(encoding="utf-8").splitlines() if dump.exists() else []
    return lines[-1].count(f"content='{text}") if lines else 0


@needs_sandbox
def test_a_text_typed_while_a_question_waits_is_answered_no_and_sent_once(project, tmp_path):
    dump = tmp_path / "requests.txt"
    api = Api(folder=project, command=recording_engine(dump, [EDIT], "Done.", "Next."))
    try:
        conversation = start_conversation(api, project)
        assert api.call("send", {"conversation": conversation, "text": "fix total"})["ok"]
        request = approval(collect(api, lambda seen: approval(seen) is not None))
        assert api.call("answer", {"request": request["request"], "option": "no"})["ok"]
        collect(api, finished)  # The page waits for the turn to end, then sends the text it kept.
        assert api.call("send", {"conversation": conversation, "text": "use 0 for an empty cart"})[
            "ok"
        ]
        collect(api, finished)
    finally:
        api._shutdown()
    assert last_request_count(dump, "use 0 for an empty cart") == 1
    assert last_request_count(dump, "fix total") == 1
    assert "The user declined this" in dump.read_text(encoding="utf-8")


@needs_sandbox
def test_two_questions_one_after_another_each_keep_their_text_once(project, tmp_path):
    dump = tmp_path / "requests.txt"
    api = Api(folder=project, command=recording_engine(dump, [EDIT], [EDIT], "Done.", "Next."))
    try:
        conversation = start_conversation(api, project)
        assert api.call("send", {"conversation": conversation, "text": "fix total"})["ok"]
        first = approval(collect(api, lambda seen: approval(seen) is not None))
        assert api.call("answer", {"request": first["request"], "option": "no"})["ok"]
        collect(api, finished)
        # The answer to the first question is gone: it cannot be answered twice.
        assert api.call("answer", {"request": first["request"], "option": "no"})["ok"] is False
        assert api.call("send", {"conversation": conversation, "text": "use 0 for an empty cart"})[
            "ok"
        ]
        second = approval(collect(api, lambda seen: approval(seen) is not None))
        assert second["request"] != first["request"]
        assert api.call("answer", {"request": second["request"], "option": "no"})["ok"]
        collect(api, finished)
        assert api.call("send", {"conversation": conversation, "text": "and then three"})["ok"]
        collect(api, finished)
    finally:
        api._shutdown()
    assert last_request_count(dump, "use 0 for an empty cart") == 1
    assert last_request_count(dump, "and then three") == 1


def test_a_model_update_from_the_engine_reaches_the_page(tmp_path, monkeypatch):
    """The engine says which model really answers; the window passes it on as a model event.
    (The scripted model here does not go through the router, so the engine's own word is checked
    by this direct update.)"""
    monkeypatch.setattr(update, "notice", lambda setting: "")
    monkeypatch.setattr(update, "personal_setting", lambda: True)
    monkeypatch.setattr(api_module.notify.Notifier, "window_kept", lambda self: None)
    api = Api(folder=None)
    try:
        told = {"sessionId": "engine-1", "modelId": "free/some-model"}
        project = SimpleNamespace(alias={"engine-1": "conv-1"}, muted=set())
        api._from_engine(project, {"method": acp.MODEL_ANSWERS, "params": told})
        events = api.call("events", {})["events"]
    finally:
        api._shutdown()
    assert {"type": "model", "conversation": "conv-1", "model": "free/some-model"} in events
