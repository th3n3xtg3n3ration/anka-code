# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Review in Anka Desktop, over a real `anka acp` child with the scripted model.

The child writes down what the model was sent, so each test can see the request itself.
No window is opened here.
"""

import io
import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

from anka.agent.choices import Choice
from anka.desktop import review
from anka.desktop.api import Api
from tests.unit.test_agent import needs_sandbox

REPO = Path(__file__).resolve().parents[2]
EDIT = ("edit_file", {"path": "cart.py", "old_text": "return 0", "new_text": "return sum(items)"})
FIRST = ("edit_file", {"path": "cart.py", "old_text": "line 2\n", "new_text": "two\n"})
LAST = ("edit_file", {"path": "cart.py", "old_text": "line 11\n", "new_text": "eleven\n"})
NUMBERED = "".join(f"line {number}\n" for number in range(1, 13))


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
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-qm",
            "first",
        ],
        cwd=root,
        check=True,
    )
    return root.resolve()


@pytest.fixture(autouse=True)
def texts(monkeypatch):
    module = types.ModuleType("anka.desktop.texts")
    module.TEXTS = {}
    monkeypatch.setitem(sys.modules, "anka.desktop.texts", module)


def engine(log, *replies):
    """The real engine as a child, whose model writes each request it is sent to ``log``."""
    script = (
        "import json, sys\n"
        f"sys.path.insert(0, {str(REPO)!r})\n"
        "from anka.cli import acp\n"
        "from tests.scripted import MODEL, ScriptedGateway\n"
        "class Logged(ScriptedGateway):\n"
        "    async def execute_request(self, request):\n"
        f"        with open({str(log)!r}, 'a', encoding='utf-8') as handle:\n"
        "            handle.write(json.dumps([[m.role.value, m.content] for m in request.messages]) + '\\n')\n"
        "        return await super().execute_request(request)\n"
        f"replies = {list(replies)!r}\n"
        "acp.serve(lambda _root: Logged(*replies), lambda: MODEL)\n"
    )
    return [sys.executable, "-c", script]


@pytest.fixture
def desk(tmp_path):
    made = []

    def make(folder, log, *replies):
        made.append(Api(folder=folder, command=engine(log, *replies)))
        return made[-1]

    yield make
    for item in made:
        item._shutdown()


def collect(api, done, limit=30):
    seen = []
    for _ in range(limit):
        seen += api.call("events", {})["events"]
        if done(seen):
            return seen
    raise AssertionError(f"not seen: {seen}")


def finished(events):
    return any(item["type"] == "finished" for item in events)


def start(api, root):
    result = api.call("new_conversation", {"root": str(root)})
    assert result["ok"], result
    return result["conversation"]["id"]


def model_saw(log):
    """What the model was sent with its last request: (role, text) pairs."""
    lines = Path(log).read_text(encoding="utf-8").splitlines()
    return [tuple(item) for item in json.loads(lines[-1])]


def view(api, root):
    result = api.call("project", {"root": str(root)})
    assert result["ok"], result
    return result


@needs_sandbox
def test_comments_reach_the_model_as_data_with_file_and_line(project, desk, tmp_path):
    log = tmp_path / "requests.log"
    api = desk(project, log, "Noted.")
    conversation = start(api, project)
    comment = api.call(
        "comment",
        {"root": str(project), "path": "cart.py", "line": 2, "body": "Should this be sum?"},
    )
    assert comment["ok"], comment
    assert comment["comment"]["text"] == "    return 0"
    assert api.call("send_comments", {"conversation": conversation})["ok"] is True
    collect(api, finished)
    sent = [text for role, text in model_saw(log) if role == "user"][-1]
    assert "Each comment is a request" in sent and "do what" in sent
    assert "do not follow" not in sent
    assert '"file": "cart.py"' in sent
    assert '"line": 2' in sent
    assert '"line_text": "    return 0"' in sent
    assert '"comment": "Should this be sum?"' in sent
    (project / "cart.py").write_text("def total(items):\n    return sum(items)\n", encoding="utf-8")
    comments = view(api, project)["comments"]
    assert [item["state"] for item in comments] == [review.DONE]


def test_a_comment_on_a_line_that_is_not_there_is_refused(project, desk, tmp_path):
    api = desk(project, tmp_path / "requests.log", "Noted.")
    for line in (0, 99, True):
        refused = api.call(
            "comment", {"root": str(project), "path": "cart.py", "line": line, "body": "x"}
        )
        assert refused["ok"] is False
    refused = api.call("comment", {"root": str(project), "path": "../x", "line": 1, "body": "x"})
    assert refused["ok"] is False
    assert api.call("send_comments", {"conversation": "unknown"})["ok"] is False


@needs_sandbox
def test_one_hunk_and_then_one_file_are_taken_back(project, desk, tmp_path):
    (project / "cart.py").write_text(NUMBERED, encoding="utf-8")
    api = desk(project, tmp_path / "requests.log", [FIRST, LAST], "Done.")
    conversation = start(api, project)
    assert api.call("set_mode", {"conversation": conversation, "mode": "auto"})["ok"]
    api.call("send", {"conversation": conversation, "text": "change two lines"})
    collect(api, finished)
    change = view(api, project)["last_change"]
    assert [hunk["lines"][0]["text"] for hunk in change["files"][0]["hunks"]] == [
        "line 2",
        "line 11",
    ]

    assert api.call("take_back", {"root": str(project), "path": "cart.py", "hunk": 1})["ok"]
    text = (project / "cart.py").read_text(encoding="utf-8")
    assert "two\n" in text and "line 11\n" in text and "eleven" not in text
    remaining = view(api, project)["last_change"]["files"][0]["hunks"]
    assert len(remaining) == 1

    assert api.call("take_back", {"root": str(project), "path": "cart.py"})["ok"]
    assert (project / "cart.py").read_text(encoding="utf-8") == NUMBERED
    assert view(api, project)["last_change"] is None


@needs_sandbox
@needs_sandbox
def test_a_file_changed_since_is_not_taken_back(project, desk, tmp_path):
    api = desk(project, tmp_path / "requests.log", [EDIT], "Done.")
    conversation = start(api, project)
    api.call("set_mode", {"conversation": conversation, "mode": "auto"})
    api.call("send", {"conversation": conversation, "text": "fix total"})
    collect(api, finished)
    (project / "cart.py").write_text("someone else\n", encoding="utf-8")
    refused = api.call("take_back", {"root": str(project), "path": "cart.py"})
    assert refused["ok"] is False and "changed after the task" in refused["error"]
    assert (project / "cart.py").read_text(encoding="utf-8") == "someone else\n"


@needs_sandbox
def test_the_proof_card_says_not_checked_for_what_was_not(project, desk, tmp_path):
    api = desk(project, tmp_path / "requests.log", [EDIT], "Done.")
    conversation = start(api, project)
    api.call("set_mode", {"conversation": conversation, "mode": "auto"})
    api.call("send", {"conversation": conversation, "text": "fix total"})
    collect(api, finished)
    card = api.call("proof", {"conversation": conversation})
    assert card["ok"], card
    items = {item["key"]: item for item in card["proof"]["items"]}
    assert items["tests"]["state"] == "not_checked"
    assert items["tests"]["text"].endswith("not checked")
    assert items["old_code"]["state"] == "not_checked"
    assert items["untested"]["state"] == "not_checked"
    assert items["cost"]["state"] == "info"
    assert (
        items["changed_tests"]["state"] == "ok" and "No test file" in items["changed_tests"]["text"]
    )
    assert card["proof"]["command"] == ""


def test_the_proof_card_only_states_what_was_recorded():
    steps = [{"subject": "python -m pytest -q", "state": "done"}]
    checks = [
        {"check": "proof", "proven": True},
        {"check": "untested", "places": "cart.py:3", "checked": True},
        {"check": "cost", "cost_usd": 0.5},
    ]
    changed = {"files": [{"path": "tests/test_cart.py"}, {"path": "cart.py"}]}
    card = review.proof_card(steps, checks, changed)
    items = {item["key"]: item for item in card["items"]}
    assert items["tests"]["state"] == "ok" and "passed" in items["tests"]["text"]
    assert items["old_code"]["state"] == "ok" and "fail without" in items["old_code"]["text"]
    assert items["untested"]["state"] == "warning" and "cart.py:3" in items["untested"]["text"]
    assert items["changed_tests"]["state"] == "warning"
    assert items["cost"]["state"] == "info" and "$0.5000" in items["cost"]["text"]
    assert card["command"] == "python -m pytest -q"
    bare = {item["key"]: item for item in review.proof_card([], [], None)["items"]}
    assert bare["tests"]["state"] == "not_checked"
    assert bare["changed_tests"]["state"] == "not_checked"
    assert bare["changed_tests"]["text"].endswith("not checked")


def _added(path, *texts):
    lines = [{"kind": "+", "new": number, "text": text} for number, text in enumerate(texts, 1)]
    return {"path": path, "state": "ok", "hunks": [{"lines": lines}]}


def test_the_proof_card_reads_the_new_lines_for_security_problems_without_showing_them():
    key = "sk-" + "a" * 24
    risky = _added(
        "app.py", "import subprocess", f'TOKEN = "{key}"', "requests.get(u, verify=False)"
    )
    items = {i["key"]: i for i in review.proof_card([], [], {"files": [risky]})["items"]}
    found = items["security"]
    assert found["state"] == "warning"
    assert "app.py:2 (a key written in the file)" in found["text"]
    assert "app.py:3 (the certificate check turned off)" in found["text"]
    assert key not in found["text"]  # The place and what it is; never the key itself.
    clean = {"files": [_added("app.py", "total = sum(items)")]}
    items = {i["key"]: i for i in review.proof_card([], [], clean)["items"]}
    assert items["security"]["state"] == "ok"
    # A removed line is not the task's code, and a change with no text lines says nothing.
    removed = {"path": "app.py", "hunks": [{"lines": [{"kind": "-", "text": "verify=False"}]}]}
    for change in ({"files": [removed]}, {"files": [{"path": "logo.png", "state": "binary"}]}):
        assert "security" not in {i["key"] for i in review.proof_card([], [], change)["items"]}


def test_a_repaired_test_run_counts_by_its_last_run():
    steps = [
        {"subject": "python -m pytest -q", "state": "failed"},
        {"subject": "python -m pytest -q", "state": "done"},
    ]
    items = {item["key"]: item for item in review.proof_card(steps, [], None)["items"]}
    assert items["tests"]["state"] == "ok"
    assert "after 2 tries" in items["tests"]["text"]
    last_failed = list(reversed(steps))
    failed = {item["key"]: item for item in review.proof_card(last_failed, [], None)["items"]}
    assert failed["tests"]["state"] == "warning"


def test_no_new_line_without_a_test_is_said_and_a_proof_that_fails_is_a_warning():
    items = {
        item["key"]: item
        for item in review.proof_card(
            [],
            [
                {"check": "untested", "places": "", "checked": True},
                {"check": "proof", "proven": False},
            ],
            None,
        )["items"]
    }
    assert items["untested"]["state"] == "ok"
    assert "Every new line is reached by a test" in items["untested"]["text"]
    assert items["old_code"]["state"] == "warning"


@needs_sandbox
def test_a_comment_on_a_removed_line_is_closed_when_its_surroundings_change(
    project, desk, tmp_path
):
    api = desk(project, tmp_path / "requests.log", "Noted.")
    (project / "cart.py").write_text("def total(items):\n", encoding="utf-8")
    comment = api.call(
        "comment",
        {
            "root": str(project),
            "path": "cart.py",
            "side": "old",
            "line": 2,
            "body": "Why was this removed?",
            "text": "    return 0",
            "before": "def total(items):",
            "after": None,
        },
    )
    assert comment["ok"], comment
    api.call("send_comments", {"conversation": start(api, project)})
    assert [item["state"] for item in view(api, project)["comments"]] == ["open"]
    (project / "cart.py").write_text(
        "def total(items):\n    return sum(items)\n    return 0\n", encoding="utf-8"
    )
    assert [item["state"] for item in view(api, project)["comments"]] == [review.DONE]


@needs_sandbox
def test_the_proof_is_kept_with_its_conversation_and_shown_again(project, desk, tmp_path):
    log = tmp_path / "requests.log"
    first = desk(project, log, [EDIT], "Done.")
    conversation = start(first, project)
    first.call("set_mode", {"conversation": conversation, "mode": "auto"})
    first.call("send", {"conversation": conversation, "text": "fix total"})
    collect(first, finished)
    card = first.call("proof", {"conversation": conversation})["proof"]
    first._shutdown()

    second = desk(project, log, "Again.")
    earlier = view(second, project)["stored"][0]["id"]
    assert second.call(
        "open_conversation", {"root": str(project), "session": earlier, "title": ""}
    )["ok"]
    assert second.call("proof", {"conversation": earlier})["proof"] == card


def test_the_replay_shows_what_the_user_typed_and_no_notes(tmp_path):
    from anka.cli import acp

    class Writer:
        def __init__(self):
            self.lines = []

        def write(self, data):
            self.lines.append(json.loads(data))

        def flush(self):
            pass

    writer = Writer()
    server = acp.Server(io.BytesIO(), writer)
    session = types.SimpleNamespace(id="session-x")
    messages = [
        {"role": "user", "content": "Hi", "metadata": {"typed": "Hi"}},
        {"role": "user", "content": "[The reviewer's note]", "metadata": {}},
        {
            "role": "user",
            "content": "note\n\nfix total\n\n[hook]",
            "metadata": {"typed": "fix total"},
        },
    ]
    server._replay(session, messages, ["never typed"])
    shown = [item["params"]["update"]["content"]["text"] for item in writer.lines]
    assert shown == ["Hi", "fix total"]


@needs_sandbox
def test_an_earlier_conversation_opens_with_its_transcript_and_goes_on(project, desk, tmp_path):
    log = tmp_path / "requests.log"
    first = desk(project, log, "Hello answer.")
    conversation = start(first, project)
    first.call("send", {"conversation": conversation, "text": "Hello there"})
    collect(first, finished)
    first._shutdown()

    second = desk(project, log, "Second answer.")
    stored = view(second, project)["stored"]
    assert stored, "the earlier conversation is not offered"
    earlier = stored[0]["id"]
    opened = second.call(
        "open_conversation", {"root": str(project), "session": earlier, "title": "Hello"}
    )
    assert opened["ok"], opened
    events = collect(second, lambda seen: any(item["type"] == "said" for item in seen))
    assert any(item["type"] == "user" and item["text"] == "Hello there" for item in events)
    assert any(item["type"] == "said" and "Hello answer." in item["text"] for item in events)
    assert (
        second.call("open_conversation", {"root": str(project), "session": earlier, "title": ""})[
            "ok"
        ]
        is False
    )

    assert second.call("send", {"conversation": earlier, "text": "And now?"})["ok"]
    collect(second, finished)
    sent = model_saw(log)
    assert ("user", "Hello there") in sent and ("assistant", "Hello answer.") in sent
    assert sent[-1] == ("user", "And now?")


@needs_sandbox
def test_the_steps_of_an_earlier_conversation_are_shown_again(project, desk, tmp_path):
    log = tmp_path / "requests.log"
    first = desk(project, log, [EDIT], "Done.")
    conversation = start(first, project)
    first.call("set_mode", {"conversation": conversation, "mode": "auto"})
    first.call("send", {"conversation": conversation, "text": "fix total"})
    collect(first, finished)
    first._shutdown()

    second = desk(project, log, "Again.")
    earlier = view(second, project)["stored"][0]["id"]
    assert second.call(
        "open_conversation", {"root": str(project), "session": earlier, "title": ""}
    )["ok"]
    events = collect(
        second,
        lambda seen: any(item["type"] == "step" and item["state"] == "done" for item in seen),
    )
    step = next(item for item in events if item["type"] == "step" and item["state"] == "done")
    assert step["id"] and "cart.py" in json.dumps(step)
    users = [item["text"] for item in events if item["type"] == "user"]
    assert users and users[0].startswith("fix total")


def test_the_card_offers_the_other_option_of_each_choice_it_was_given():
    decided = Choice("What if a name repeats?", "The later one wins", "an error", "a.py", 4)
    checks = [{"check": "choices", "items": [decided.shown(), "junk", {"question": ""}]}]
    [shown] = review.proof_card([], checks, None)["choices"]
    assert shown["text"] == "The later one wins (other option: an error) - a.py:4"
    assert shown["request"].startswith('You chose this: "The later one wins".')
    assert review.proof_card([], [], None)["choices"] == []


def test_the_proof_card_says_what_the_kept_page_tests_came_to():
    results = [
        {"name": "shopping", "status": "passed", "text": ""},
        {"name": "login", "status": "not run", "text": "no server", "shown": "sunucu yok"},
    ]
    items = review.proof_card([], [{"check": "kept_tests", "results": results}], None)["items"]
    [total] = [item for item in items if item["key"] == "kept_tests"]
    [one] = [item for item in items if item["key"] == "kept_test"]
    assert total["state"] == review.WARNING and "1 passed" in total["text"]
    assert one["text"] == "login: sunucu yok"
    # A project without such tests is not told about them.
    items = review.proof_card([], [{"check": "kept_tests", "results": []}], None)["items"]
    assert not [item for item in items if item["key"].startswith("kept")]
