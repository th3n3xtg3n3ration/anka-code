# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka acp` over real pipes, with a scripted model."""

import asyncio
import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from anka.agent import Approval
from anka.agent.permissions import Permissions
from anka.cli import acp
from anka.desktop.api import Api
from anka.workspace import config_root
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import needs_sandbox

EDIT = call("edit_file", path="cart.py", old_text="return 0", new_text="return sum(items)")
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 16).decode("ascii")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root.resolve()


class Editor:
    """Stand in for an editor: speak to the server over two pipes."""

    def __init__(self, *replies):
        to_server, from_editor = os.pipe()
        to_editor, from_server = os.pipe()
        self.gateway = ScriptedGateway(*replies)
        self.files = [
            os.fdopen(to_server, "rb"),
            os.fdopen(from_server, "wb"),
            os.fdopen(from_editor, "wb"),
            os.fdopen(to_editor, "rb"),
        ]
        self.output, self.input = self.files[2], self.files[3]
        server = acp.Server(self.files[0], self.files[1], lambda _root: self.gateway, lambda: MODEL)
        self.running = asyncio.ensure_future(server.run())
        self.seen = []
        self.number = 0

    def write(self, line):
        self.output.write(line + b"\n")
        self.output.flush()

    def send(self, **message):
        self.write(json.dumps({"jsonrpc": "2.0", **message}).encode("utf-8"))

    async def read(self):
        line = await asyncio.wait_for(asyncio.to_thread(self.input.readline), 20)
        assert line.endswith(b"\n"), "the server ended"
        message = json.loads(line)
        assert message["jsonrpc"] == "2.0"
        self.seen.append(message)
        return message

    async def until(self, wanted):
        while not wanted(message := await self.read()):
            pass
        return message

    def ask(self, method, **params):
        self.number += 1
        self.send(id=self.number, method=method, params=params)
        return self.number

    async def answer(self, number):
        return await self.until(lambda item: item.get("id") == number and "method" not in item)

    async def request(self, method, **params):
        return await self.answer(self.ask(method, **params))

    async def start(self, project):
        await self.request("initialize", protocolVersion=1, clientCapabilities={})
        created = await self.request("session/new", cwd=str(project), mcpServers=[])
        return created["result"]["sessionId"]

    def prompt(self, session, text):
        return self.ask(
            "session/prompt", sessionId=session, prompt=[{"type": "text", "text": text}]
        )

    async def permission(self):
        return await self.until(lambda item: item.get("method") == "session/request_permission")

    def choose(self, question, option):
        outcome = {"outcome": "selected", "optionId": option}
        self.send(id=question["id"], result={"outcome": outcome})

    def updates(self, kind):
        found = [item for item in self.seen if item.get("method") == "session/update"]
        updates = [item["params"]["update"] for item in found]
        return [item for item in updates if item.get("sessionUpdate") == kind]

    async def close(self):
        self.output.close()
        await asyncio.wait_for(self.running, 20)
        for item in self.files:
            item.close()


@pytest.fixture
async def editors():
    made = []

    def make(*replies):
        made.append(Editor(*replies))
        return made[-1]

    yield make
    for editor in made:
        await editor.close()


@needs_sandbox
async def test_a_whole_turn_with_an_approval_and_a_cancel(project, editors):
    again = call("write_file", path="new.py", content="x = 1")
    editor = editors(call("read_file", path="cart.py"), EDIT, "Fixed.", again, "Still here.")
    first = await editor.request("initialize", protocolVersion=1, clientCapabilities={})
    assert first["result"]["protocolVersion"] == acp.PROTOCOL_VERSION == 1
    assert first["result"]["agentCapabilities"]["promptCapabilities"]["image"] is True
    created = (await editor.request("session/new", cwd=str(project), mcpServers=[]))["result"]
    session = created["sessionId"]
    assert created["modes"]["currentModeId"] == "ask"
    assert [mode["id"] for mode in created["modes"]["availableModes"]] == ["ask", "auto", "plan"]

    turn = editor.prompt(session, "fix it")
    question = await editor.permission()
    asked = question["params"]
    assert asked["sessionId"] == session and asked["toolCall"]["status"] == "pending"
    diff = asked["toolCall"]["content"][0]
    assert (diff["type"], diff["path"]) == ("diff", str(project / "cart.py"))
    assert "return 0" in diff["oldText"] and "return sum(items)" in diff["newText"]
    kinds = [option["kind"] for option in asked["options"]]
    assert kinds == ["allow_once", "allow_always", "reject_once"]
    # Nothing is written before the answer.
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    editor.choose(question, "yes")
    assert (await editor.answer(turn))["result"] == {"stopReason": "end_turn"}
    assert "return sum(items)" in (project / "cart.py").read_text(encoding="utf-8")

    calls = editor.updates("tool_call")
    assert [item["kind"] for item in calls] == ["read", "edit"]
    assert calls[0]["locations"] == [{"path": str(project / "cart.py")}]
    done = [item for item in editor.updates("tool_call_update") if item.get("status")]
    assert [item["status"] for item in done] == ["completed", "in_progress", "completed"]
    assert done[-1]["toolCallId"] == asked["toolCall"]["toolCallId"] == calls[1]["toolCallId"]
    assert done[-1]["content"][0]["type"] == "diff"
    said = "".join(item["content"]["text"] for item in editor.updates("agent_message_chunk"))
    assert said.strip() == "Fixed."

    # Stopping while the editor's user still has to decide.
    turn = editor.prompt(session, "one more file")
    question = await editor.permission()
    busy = await editor.answer(editor.prompt(session, "and another"))
    assert busy["result"] == {"stopReason": "end_turn"}  # Taken by the work at its next step.
    editor.send(method="session/cancel", params={"sessionId": session})
    assert (await editor.answer(turn))["result"] == {"stopReason": "cancelled"}
    assert not (project / "new.py").exists()
    last = editor.updates("tool_call_update")[-1]
    assert (last["toolCallId"], last["status"]) == (
        question["params"]["toolCall"]["toolCallId"],
        "failed",
    )
    # An answer that comes too late allows nothing, and the conversation goes on.
    editor.choose(question, "yes")
    turn = editor.prompt(session, "are you there?")
    assert (await editor.answer(turn))["result"] == {"stopReason": "end_turn"}
    assert not (project / "new.py").exists()
    assert "the user stopped this turn" in editor.gateway.results()[-1]


async def test_always_is_remembered_outside_the_project_and_modes_apply(project, editors):
    command = call("run_command", command="echo hi", access="full")
    more = call("write_file", path="b.py", content="b = 2")
    editor = editors(
        command,
        "Ran it.",
        call("write_file", path="a.py", content="a = 1"),
        more,
        "Wrote.",
        EDIT,
        "No.",
    )
    session = await editor.start(project)
    turn = editor.prompt(session, "say hi")
    question = await editor.permission()
    assert question["params"]["toolCall"]["kind"] == "execute"
    assert "echo hi" in question["params"]["toolCall"]["content"][0]["content"]["text"]
    editor.choose(question, "always")
    assert (await editor.answer(turn))["result"] == {"stopReason": "end_turn"}
    store = Permissions(project)
    assert store.allows("full:echo hi")
    assert config_root() in store.path.parents and project not in store.path.parents
    assert not [path for path in project.rglob("*") if "permission" in path.name]

    # "Always" for an edit means the rest of the session, and the editor is told.
    turn = editor.prompt(session, "two files")
    editor.choose(await editor.permission(), "always")
    assert (await editor.answer(turn))["result"] == {"stopReason": "end_turn"}
    assert (project / "a.py").exists() and (project / "b.py").exists()
    assert editor.updates("current_mode_update") == [
        {"sessionUpdate": "current_mode_update", "currentModeId": "auto"}
    ]
    assert len([item for item in editor.seen if item.get("method", "").endswith("permission")]) == 2

    # Plan mode changes nothing, and an unknown mode is refused.
    assert (await editor.request("session/set_mode", sessionId=session, modeId="plan"))[
        "result"
    ] == {}
    refused = await editor.request("session/set_mode", sessionId=session, modeId="root")
    assert refused["error"]["code"] == acp.INVALID_PARAMS
    turn = editor.prompt(session, "change it")
    assert (await editor.answer(turn))["result"] == {"stopReason": "end_turn"}
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    assert editor.updates("tool_call_update")[-1]["status"] == "failed"


@needs_sandbox
async def test_a_declined_edit_and_a_plan_and_a_picture(project, editors):
    steps = [{"step": "Read", "status": "done"}, {"step": "Edit", "status": "in_progress"}]
    editor = editors(call("update_plan", steps=steps), EDIT, "never sent")
    session = await editor.start(project)
    blocks = [
        {"type": "text", "text": "look at "},
        {"type": "resource_link", "uri": (project / "cart.py").as_uri(), "name": "cart.py"},
        {"type": "image", "mimeType": "image/png", "data": PNG},
    ]
    turn = editor.ask("session/prompt", sessionId=session, prompt=blocks)
    question = await editor.permission()
    # A broken answer is no permission.
    editor.send(id=question["id"], result={"outcome": {"outcome": "selected", "optionId": "sure"}})
    assert (await editor.answer(turn))["result"] == {"stopReason": "end_turn"}
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    assert editor.updates("plan")[0]["entries"] == [
        {"content": "Read", "priority": "medium", "status": "completed"},
        {"content": "Edit", "priority": "medium", "status": "in_progress"},
    ]
    sent = editor.gateway.requests[0].messages[-1]
    assert sent.content.startswith("look at cart.py\n\n[Hints")
    assert [image["media_type"] for image in sent.metadata["images"]] == ["image/png"]


async def test_wrong_and_hostile_messages_get_errors_and_run_nothing(project, editors, monkeypatch):
    monkeypatch.setattr(acp, "MAX_LINE_BYTES", 2_000)
    editor = editors()

    async def error(line):
        editor.write(line if isinstance(line, bytes) else json.dumps(line).encode("utf-8"))
        return (await editor.read())["error"]["code"]

    new = {"jsonrpc": "2.0", "id": 1, "method": "session/new", "params": {"cwd": str(project)}}
    assert await error(new) == acp.INVALID_REQUEST  # Before initialize.
    assert await error(b"{not json") == acp.PARSE_ERROR
    assert await error(b"\xff\xfe") == acp.PARSE_ERROR
    assert await error(b"[" * 100_000) == acp.INVALID_REQUEST  # Longer than a line may be.
    assert await error(b"[" * 1_500) == acp.PARSE_ERROR
    assert await error([1, 2]) == acp.INVALID_REQUEST
    assert (
        await error({"jsonrpc": "2.0", "id": {"a": 1}, "method": "initialize"})
        == acp.INVALID_REQUEST
    )
    assert await error({"jsonrpc": "2.0", "id": 2}) == acp.INVALID_REQUEST
    assert await error({**new, "method": "initialize", "params": {}}) == acp.INVALID_PARAMS

    assert (await editor.request("initialize", protocolVersion=99))["result"][
        "protocolVersion"
    ] == 1
    session = (await editor.request("session/new", cwd=str(project)))["result"]["sessionId"]
    for method, params, code in (
        ("fs/read_text_file", {"path": "/etc/passwd"}, acp.METHOD_NOT_FOUND),
        ("_vendor/anything", {}, acp.METHOD_NOT_FOUND),
        ("session/new", {"cwd": "relative"}, acp.INVALID_PARAMS),
        ("session/new", {"cwd": str(project / "missing")}, acp.INVALID_PARAMS),
        ("session/new", {"cwd": str(project / "cart.py")}, acp.INVALID_PARAMS),
        ("session/new", {"cwd": ["/"]}, acp.INVALID_PARAMS),
        ("session/prompt", {"sessionId": "other", "prompt": []}, acp.NOT_FOUND),
        ("session/prompt", {"sessionId": ["x"], "prompt": []}, acp.NOT_FOUND),
        ("session/prompt", {"sessionId": session, "prompt": "do it"}, acp.INVALID_PARAMS),
        ("session/prompt", {"sessionId": session, "prompt": []}, acp.INVALID_PARAMS),
        (
            "session/prompt",
            {"sessionId": session, "prompt": [{"type": "audio"}]},
            acp.INVALID_PARAMS,
        ),
        (
            "session/prompt",
            {"sessionId": session, "prompt": [{"type": "image", "data": "!!", "mimeType": "x"}]},
            acp.INVALID_PARAMS,
        ),
        ("authenticate", {"methodId": "x"}, acp.INVALID_PARAMS),
    ):
        assert (await editor.request(method, **params))["error"]["code"] == code, (method, params)
    editor.number += 1
    editor.send(id=editor.number, method="session/new", params=["/"])
    assert (await editor.answer(editor.number))["error"]["code"] == acp.INVALID_PARAMS

    # None of these is answered, and the server is still there afterwards.
    editor.write(b"")
    editor.send(method="session/cancel", params={"sessionId": ["x"]})
    editor.send(method="session/cancel", params="now")
    editor.send(method="unknown/notification", params={})
    editor.send(id=77, result={"outcome": {"outcome": "selected", "optionId": "yes"}})
    seen = len(editor.seen)
    assert "result" in await editor.request("initialize", protocolVersion=1)
    assert len(editor.seen) == seen + 1
    assert editor.gateway.requests == []


async def test_idle_sessions_make_room_for_new_ones(project, editors, monkeypatch):
    monkeypatch.setattr(acp, "MAX_SESSIONS", 2)
    editor = editors("Yes.")
    first = await editor.start(project)
    for _ in range(2):
        created = await editor.request("session/new", cwd=str(project))
    gone = await editor.answer(editor.prompt(first, "hello?"))
    assert gone["error"]["code"] == acp.NOT_FOUND
    turn = editor.prompt(created["result"]["sessionId"], "hello?")
    assert (await editor.answer(turn))["result"] == {"stopReason": "end_turn"}


def test_streamed_text_comes_by_lines_without_reasoning_or_calls_written_as_text():
    sent, models = [], []

    class Listener:
        def notify(self, method, params):
            if method == acp.MODEL_ANSWERS:
                models.append(params["modelId"])
            else:
                sent.append(params["update"])

    events = acp.EditorEvents(Listener(), Path("/project"))
    events.session = SimpleNamespace(id="s", mode="ask")
    events.stream("start", "model")
    events.stream("reasoning", "hm")
    pieces = ("<think>secret</think>Let me ", "look.\nTO", 'OL {"name": "read_file"}')
    for piece in pieces:
        events.stream("text", piece)
    events.message("Let me look.")
    events.stream("start", "model")
    for piece in ("It sums.\nThat ", "is all."):
        events.stream("text", piece)
    events.message("It sums.\nThat is all.")
    assert models == ["model"]  # Told once, under a name that is not one of the protocol's.
    assert [item["sessionUpdate"] for item in sent][0] == "agent_thought_chunk"
    assert [item["content"]["text"] for item in sent[1:]] == [
        "Let me look.\n",
        "\n\nIt sums.\n",
        "That is all.",
    ]


async def test_what_was_checked_goes_only_to_who_asked_for_it(project, editors):
    # The kind is not in the protocol: another editor could take it for an error.
    editor = editors("Hello.")
    session = await editor.start(project)
    assert "result" in await editor.answer(editor.prompt(session, "hi"))
    assert editor.updates("agent_message_chunk") and not editor.updates("anka_check")


async def test_a_question_between_two_steps_gets_a_step_of_its_own():
    sent, asked, answers = [], [], ["always", ""]

    class Listener:
        def notify(self, _method, params):
            sent.append(params["update"])

        async def ask(self, _session, _tool_call, options):
            asked.append([option["optionId"] for option in options])
            return answers.pop(0)

    events = acp.EditorEvents(Listener(), Path("/project"))
    events.session = SimpleNamespace(id="s", mode="ask")
    detail = "ruff format a.py\nIn the sandbox: may change project files, no network"
    formatter = Approval("command", "Run this command?", detail, rule="write:ruff format a.py")
    decision = await events.approve(formatter)
    assert (decision.allowed, decision.always) == (True, True)
    assert [(item["sessionUpdate"], item["status"]) for item in sent] == [
        ("tool_call", "pending"),
        ("tool_call_update", "completed"),
    ]
    assert "ruff format a.py" in sent[0]["content"][0]["content"]["text"]
    # What cannot be remembered is not offered for good, and no answer is a no.
    page = Approval("fetch", "Fetch from example.com?", "https://example.com/x")
    assert not (await events.approve(page)).allowed
    assert asked == [["yes", "always", "no"], ["yes", "no"]]
    assert sent[-1]["status"] == "failed"


@needs_sandbox
def test_nothing_but_the_protocol_reaches_stdout(project, tmp_path):
    """The real program: what prints meanwhile, also from a child, lands on stderr."""
    script = (
        "import os, subprocess, sys\n"
        "from anka.cli import acp\n"
        "from tests.scripted import MODEL, ScriptedGateway\n"
        "def noisy(_request):\n"
        "    print('printed')\n"
        "    os.write(1, b'written\\n')\n"
        "    subprocess.run([sys.executable, '-c', 'print(\"from a child\")'], check=True)\n"
        "    return 'Hello.'\n"
        "print('before')\n"
        "acp.serve(lambda _root: ScriptedGateway(noisy), lambda: MODEL)\n"
    )
    messages = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": 1}},
        {"id": 2, "method": "session/new", "params": {"cwd": str(project)}},
    ]
    process = subprocess.Popen(
        [sys.executable, "-c", script],
        cwd=Path(__file__).parents[2],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        seen = []

        def request(message):
            process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
            process.stdin.flush()
            while True:
                line = process.stdout.readline()
                if line.strip() == b"before":  # Printed before the server took over.
                    continue
                seen.append(json.loads(line))
                if seen[-1].get("id") == message["id"]:
                    return seen[-1]

        for message in messages:
            answer = request(message)
        prompt = [{"type": "text", "text": "hi"}]
        params = {"sessionId": answer["result"]["sessionId"], "prompt": prompt}
        assert request({"id": 3, "method": "session/prompt", "params": params})["result"] == {
            "stopReason": "end_turn"
        }
        rest, errors = process.communicate(timeout=30)
    finally:
        process.kill()
        process.wait()
    assert rest == b"" and process.returncode == 0
    assert any(item.get("method") == "session/update" for item in seen)
    for noise in (b"printed", b"written", b"from a child"):
        assert noise in errors


async def test_the_choices_go_to_an_editor_that_asked_for_checks(project, editors):
    reply = call(
        "note_choice",
        question="What if a name repeats?",
        chosen="The later one wins",
        other="an error",
    )
    # Choices are only shown for a turn that changed something.
    write = call("write_file", path="new.py", content="x = 1")
    asking = editors(reply, write, "Done.")
    await asking.request(
        "initialize", protocolVersion=1, clientCapabilities={"_meta": {"anka/checks": True}}
    )
    session = (await asking.request("session/new", cwd=str(project), mcpServers=[]))["result"]
    turn = asking.prompt(session["sessionId"], "hi")
    asking.choose(await asking.permission(), "yes")
    assert "result" in await asking.answer(turn)
    [check] = [item for item in asking.updates("anka_check") if item.get("check") == "choices"]
    assert check["items"][0]["text"] == "The later one wins (other option: an error)"

    (project / "new.py").unlink()
    silent = editors(reply, write, "Done.")
    session = await silent.start(project)
    turn = silent.prompt(session, "hi")
    silent.choose(await silent.permission(), "yes")
    assert "result" in await silent.answer(turn)
    assert not silent.updates("anka_check")


def test_only_a_plain_model_name_from_the_window_is_taken_for_a_prompt():
    from anka.cli.acp import _choice

    assert _choice({"_meta": {"model": "anka-test/model-a:free"}}) == "anka-test/model-a:free"
    assert _choice({"_meta": {"model": "x; rm -rf ~"}}) == ""
    assert _choice({"_meta": {"model": 3}}) == ""
    assert _choice({"_meta": "model-a"}) == ""
    assert _choice({}) == ""


async def test_a_stored_conversation_without_messages_shows_its_requests_and_answers(
    project, editors
):
    from anka.conversation.session import ConversationSession, ConversationTurn, SessionManager

    stored = ConversationSession(session_id="session-kept01")
    stored.workspace = str(project)
    stored.turns.append(
        ConversationTurn(
            turn_id="1", user_prompt="Round the tax", assistant_response="Done, per line."
        )
    )
    SessionManager().save_session(stored)
    editor = editors()
    await editor.request("initialize", protocolVersion=1, clientCapabilities={})
    loaded = await editor.request(
        "session/load", sessionId="session-kept01", cwd=str(project), mcpServers=[]
    )
    assert "error" not in loaded
    users = [item["content"]["text"] for item in editor.updates("user_message_chunk")]
    said = [item["content"]["text"] for item in editor.updates("agent_message_chunk")]
    assert users == ["Round the tax"] and said == ["Done, per line."]


@needs_sandbox
async def test_a_stop_word_during_an_editor_turn_stops_it_and_writes_nothing(project, editors):
    editor = editors(EDIT, "Never asked.")
    session = await editor.start(project)
    turn = editor.prompt(session, "fix it")
    await editor.permission()
    stopped = await editor.answer(editor.prompt(session, "enough"))
    assert stopped["result"] == {"stopReason": "cancelled"}
    assert (await editor.answer(turn))["result"] == {"stopReason": "cancelled"}
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    assert len(editor.gateway.requests) == 1  # No model is asked after the stop word.


@needs_sandbox
async def test_a_question_during_an_editor_turn_is_answered_without_tools(project, editors):
    editor = editors(EDIT, "Because the edit was asked for.", "Fixed.")
    session = await editor.start(project)
    turn = editor.prompt(session, "fix it")
    question = await editor.permission()
    taken = await editor.answer(editor.prompt(session, "why this change?"))
    assert taken["result"] == {"stopReason": "end_turn"}
    editor.choose(question, "yes")
    assert (await editor.answer(turn))["result"] == {"stopReason": "end_turn"}
    said = "".join(item["content"]["text"] for item in editor.updates("agent_message_chunk"))
    assert "Because the edit was asked for." in said
    assert editor.gateway.requests[1].tools == []  # The answer is words only.
    assert "return sum(items)" in (project / "cart.py").read_text(encoding="utf-8")


def test_what_anka_does_between_words_is_told_apart_from_a_thought(monkeypatch):
    sent, shown = [], []
    listener = SimpleNamespace(notify=lambda _method, params: sent.append(params["update"]))
    events = acp.EditorEvents(listener, Path("/project"))
    events.session = SimpleNamespace(id="s", mode="ask")
    events.working("Checking the code")
    events.stream("reasoning", "hm")
    # Another editor shows it as before; our window takes it as its line of the work.
    assert [item["sessionUpdate"] for item in sent] == ["agent_thought_chunk"] * 2
    window = SimpleNamespace(_emit=shown.append)
    for update in sent:
        Api._update(window, "c", update)
    assert [(item["type"], item["text"]) for item in shown] == [
        ("working", "Checking the code"),
        ("thought", "hm"),
    ]


async def test_rewind_goes_back_before_a_request_with_its_files_or_without(project, editors):
    editor = editors("Hello.", EDIT, "Fixed.", "Hi again.")
    session = await editor.start(project)
    assert (await editor.answer(editor.prompt(session, "say hi")))["result"][
        "stopReason"
    ] == "end_turn"
    turn = editor.prompt(session, "fix it")
    editor.choose(await editor.permission(), "yes")
    assert (await editor.answer(turn))["result"]["stopReason"] == "end_turn"
    assert "return sum(items)" in (project / "cart.py").read_text(encoding="utf-8")

    unknown = await editor.request(
        "session/rewind", sessionId=session, request="never asked", files=True
    )
    assert "error" in unknown
    loose = await editor.request("session/rewind", sessionId=session, request="fix it", files="yes")
    assert "error" in loose
    assert "return sum(items)" in (project / "cart.py").read_text(encoding="utf-8")

    back = await editor.request("session/rewind", sessionId=session, request="fix it", files=True)
    assert back["result"] == {"files": ["cart.py"]}
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    # The request is gone from the conversation: the next request comes after "say hi".
    assert (await editor.answer(editor.prompt(session, "again")))["result"][
        "stopReason"
    ] == "end_turn"
    sent = [message.content for message in editor.gateway.requests[-1].messages]
    assert not any("fix it" in str(text) for text in sent)
    assert any("say hi" in str(text) for text in sent)


def test_a_turn_says_how_the_tests_went_when_they_ran():
    from anka.agent.engine import TurnReport
    from anka.execution.validation import ValidationReport, ValidationStatus

    assert acp._turn_result(TurnReport()) == {"stopReason": "end_turn"}
    ran = ValidationReport(ValidationStatus.PASSED, output="===== 12 passed in 0.5s =====")
    assert acp._turn_result(TurnReport(validation=ran)) == {
        "stopReason": "end_turn",
        "_meta": {"anka": {"tests": "passed", "testsPassed": 12}},
    }
    broke = ValidationReport(ValidationStatus.FAILED, output="1 failed")
    assert acp._turn_result(TurnReport(validation=broke))["_meta"]["anka"]["tests"] == "failed"
