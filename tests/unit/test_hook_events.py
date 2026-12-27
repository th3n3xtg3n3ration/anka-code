# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Hooks around a conversation, their answers, and the notice that Anka waits."""

import asyncio
import json
import subprocess
import sys
import time
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.agent import hooks as hooks_module
from anka.agent.hooks import (
    GO_ON,
    GUARD,
    MAX_ANSWER_CHARS,
    MAX_GO_ON,
    Hooks,
    budget_for,
    hook_id,
    read_answer,
)
from anka.cli import language, notify
from anka.cli.config.manager import ConfigError, ConfigManager
from anka.cli.notify import Notifier, folder_name
from anka.cli.ui.agent_view import AgentView
from anka.execution.autonomous import AutonomousExecutor
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import make, needs_commands

WRITE = call("write_file", path="new.txt", content="x")


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    return folder


def answer(**values):
    """A hook that prints one JSON object."""
    return f"cat > /dev/null; printf '%s' '{json.dumps(values)}'"


def logged(log):
    return f"cat >> {log.as_posix()}; echo >> {log.as_posix()}"


def events_in(log):
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def sent(gateway, index=-1):
    """What the model read as the user's messages with one of its requests."""
    messages = gateway.requests[index].messages
    return "\n".join(item.content for item in messages if item.role is MessageRole.USER)


# Answers -------------------------------------------------------------------


@pytest.mark.parametrize(
    "printed",
    [
        "",
        "all fine",
        "[1, 2]",
        '"deny"',
        "x" * 3_000_000,
    ],
)
def test_what_is_not_one_object_with_an_answer_says_nothing(printed):
    said = read_answer(printed, GUARD)
    assert (said.decision, said.reason, said.context, said.problem) == ("", "", "", "")


@pytest.mark.parametrize(
    "printed",
    [
        '{"decision": "deny"} and more',
        'warning: old\n{"decision": "deny"}',
        '{"decision": "deny"',
        'checking\n{"decision": "allow"}\n{"decision": "deny"}',
    ],
)
def test_a_guard_that_prints_a_broken_or_later_refusal_is_refused(printed):
    said = read_answer(printed, GUARD)
    assert said.problem or said.decision == "deny"


def test_a_nested_decision_is_not_an_answer_for_a_guard():
    said = read_answer('{"event": "before_tool", "arguments": {"decision": "deny"}}', GUARD)
    assert (said.decision, said.problem) == ("", "")


@pytest.mark.parametrize(
    "printed",
    [
        '{"decision": true}',
        '{"decision": {"deny": 1}}',
        '{"decision": "block"}',
        '{"decision": "continue"}',
        '{"decision": "allow", "reason": ["no"]}',
        '{"context": {"nested": {"deeper": "text"}}}',
        '{"context": null}',
    ],
)
def test_an_answer_with_a_wrong_value_is_a_problem_and_no_consent(printed):
    said = read_answer(printed, GUARD)
    assert "not valid" in said.problem and not (said.decision or said.context)


def test_a_long_answer_is_cut_and_only_known_decisions_count():
    said = read_answer(json.dumps({"decision": " deny ", "reason": "r" * 9_000}), GUARD)
    assert said.decision == "deny" and len(said.reason) == hooks_module.MAX_ANSWER_CHARS
    assert read_answer('{"decision": "continue", "reason": "more"}', GO_ON).reason == "more"
    assert "does not exist here" in read_answer('{"decision": "deny"}', GO_ON).problem


async def test_a_hook_that_never_stops_printing_is_stopped(root, monkeypatch):
    monkeypatch.setattr(hooks_module, "MAX_PRINTED_CHARS", 50_000)
    told = await Hooks(prompt=["yes 0123456789"]).sent(root, "ask", "go")
    assert "printed too much" in told.refusal


@pytest.mark.skipif(
    sys.platform == "win32", reason="uses POSIX shell quoting or file names Windows does not allow"
)
async def test_megabytes_and_a_hook_that_never_ends_do_no_harm(root, monkeypatch):
    much = f"{sys.executable} -c \"print('x' * 1_500_000)\""
    told = await Hooks(session_start=[much]).started(root, resumed=False)
    assert (told.problems, told.context) == ([], "")
    monkeypatch.setattr(hooks_module, "HOOK_SECONDS", 0.5)
    told = await Hooks(needs_input=["sleep 30"]).waiting(root, "ask", "command", "Run?")
    assert "took longer" in told.problems[0]


# Events --------------------------------------------------------------------


async def test_hooks_that_only_repeat_their_input_change_nothing(root):
    every = Hooks({"*": "cat"}, {"*": "cat"}, ["cat"], ["cat"], ["cat"], ["cat"], ["cat"])
    agent, gateway, events = make(root, WRITE, "Done.", hooks=every)
    report = await agent.run("go", model=MODEL, mode="auto")
    assert (report.status, report.changed, events.notes) == ("done", ["new.txt"], [])
    assert len(gateway.requests) == 2 and sent(gateway) == "go"
    assert "hook" not in gateway.results()[0]


async def test_a_prompt_hook_sees_the_request_and_adds_to_it(root, tmp_path):
    log = tmp_path / "log"
    hooks = Hooks(prompt=[logged(log), answer(context="The ticket is ANKA-7")])
    agent, gateway, _events = make(root, "Done.", hooks=hooks)
    await agent.run("fix the 'bug' $(touch hacked)", model=MODEL, mode="plan")
    [event] = events_in(log)
    assert event == {
        "event": "prompt",
        "project": str(root.resolve()),
        "mode": "plan",
        "text": "fix the 'bug' $(touch hacked)",
    }
    assert "[Added by a hook of the user:\nThe ticket is ANKA-7]" in sent(gateway)
    assert not (root / "hacked").exists()


@pytest.mark.parametrize(
    "guard, why",
    [
        ("echo 'no keys in requests'; exit 2", "no keys in requests"),
        (answer(decision="deny", reason="not today"), "not today"),
        (answer(decision="deny"), "a hook of the user said no"),
        (answer(decision="block", reason="copied from elsewhere"), "not valid"),
        (answer(context=["not", "text"]), "not valid"),
        ("/no/such/hook", "/no/such/hook"),
    ],
)
async def test_a_refused_request_is_never_sent_or_remembered(root, guard, why):
    agent, gateway, _events = make(root, "never asked", hooks=Hooks(prompt=[guard]))
    report = await agent.run("go", model=MODEL)
    assert report.status == "refused" and why in report.text
    assert gateway.requests == [] and agent.messages == [] and agent.points == []
    assert agent.sessions.get_or_create_session().turns == []


async def test_the_guard_for_requests_holds_for_tasks_too(root):
    def task(guard):
        gateway = ScriptedGateway("Hello.")
        executor = AutonomousExecutor(root_path=root, gateway=gateway, model_name=MODEL)
        executor.live, executor.hooks = False, Hooks(prompt=[guard])
        executor.console = executor.view.console = Console(file=StringIO(), width=200)
        return executor, gateway

    executor, gateway = task("grep -q password && { echo 'no passwords'; exit 1; } || exit 0")
    assert not await executor.execute_autonomous_task("the password is x", approval_mode="Plan")
    assert "refused this task: no passwords" in executor.last_outcome.error
    assert gateway.requests == []

    executor, gateway = task(answer(context="The ticket is ANKA-7"))
    assert await executor.execute_autonomous_task("say hello", approval_mode="Plan")
    assert "[Added by a hook of the user:\nThe ticket is ANKA-7]" in sent(gateway, 0)


async def test_a_conversation_tells_its_start_once(root, tmp_path):
    log = tmp_path / "log"
    hooks = Hooks(session_start=[logged(log), answer(context="Today is a holiday")])
    agent, gateway, _events = make(root, "One.", "Two.", "Three.", hooks=hooks)
    await agent.run("first", model=MODEL)
    await agent.run("second", model=MODEL)
    assert sent(gateway, 0).count("Today is a holiday") == 1
    assert sent(gateway, 1).count("Today is a holiday") == 1  # Still the first message.
    assert [event["resumed"] for event in events_in(log)] == [False]
    agent.new_conversation()
    await agent.run("third", model=MODEL)
    assert len(events_in(log)) == 2 and "Today is a holiday" in sent(gateway, 2)


async def test_helpers_do_not_start_conversations_or_send_prompts(root, tmp_path):
    log = tmp_path / "log"
    hooks = Hooks(session_start=[logged(log)], prompt=[logged(log)], compact=[logged(log)])
    agent, _gateway, _events = make(
        root, call("research", questions=["What is here?"]), "Nothing.", "Done.", hooks=hooks
    )
    await agent.run("go", model=MODEL)
    assert [event["event"] for event in events_in(log)] == ["session_start", "prompt"]


async def test_the_end_may_ask_for_more_a_few_times(root, tmp_path):
    log = tmp_path / "log"
    more = f"{logged(log)}; printf '%s' '{json.dumps({'decision': 'continue', 'reason': 'x?'})}'"
    replies = ["Done."] * (MAX_GO_ON + 1)
    agent, gateway, events = make(root, *replies, "never asked", hooks=Hooks(done=[more]))
    report = await agent.run("go", model=MODEL)
    assert report.status == "done" and len(gateway.requests) == MAX_GO_ON + 1
    assert [event["went_on"] for event in events_in(log)] == list(range(MAX_GO_ON + 1))
    assert "[A hook of the user asks you to go on with this request:\nx?]" in sent(gateway)
    assert sum("asked Anka to go on: x?" in note for note in events.notes) == MAX_GO_ON
    assert sum("is the limit" in note for note in events.notes) == 1


async def test_a_stopped_or_unattended_task_does_not_go_on(root):
    hooks = Hooks(done=[answer(decision="continue", reason="more")])
    same = [call("read_file", path="none.txt")] * 6
    agent, gateway, events = make(root, *same, "never asked", hooks=hooks)
    report = await agent.run("go", model=MODEL)
    assert report.status == "stopped" and not any("go on" in note for note in events.notes)

    executor = AutonomousExecutor(root_path=root, gateway=ScriptedGateway("Hi."), model_name=MODEL)
    executor.live, executor.hooks = False, hooks
    executor.console = executor.view.console = Console(file=StringIO(), width=200)
    await executor.execute_autonomous_task("say hi", approval_mode="Plan")
    assert "only works in the console" in executor.console.file.getvalue()


async def test_a_summary_can_get_an_addition(root, tmp_path):
    log = tmp_path / "log"
    hooks = Hooks(compact=[logged(log), answer(context="Keep the plan in PLAN.md")])
    agent, gateway, _events = make(root, "Done.", "A summary.", "Again.", hooks=hooks)
    await agent.run("go", model=MODEL)
    await agent.compact(MODEL)
    assert agent.messages[0].content.endswith(
        "A summary.\n\n[Added by a hook of the user:\nKeep the plan in PLAN.md]"
    )
    assert [(event["event"], event["trigger"]) for event in events_in(log)] == [
        ("compact", "manual")
    ]


# Waiting -------------------------------------------------------------------


class Asking:
    """A screen whose question stays open until the test answers it."""

    def __init__(self):
        self.state = SimpleNamespace(mode="ask")
        self.answer = None
        self.titles = []

    def set_title(self, text):
        self.titles.append(text)

    async def choose_async(self, _title, _options, **_how):
        self.answer = asyncio.get_running_loop().create_future()
        return await self.answer


async def test_waiting_is_told_while_the_question_is_open(root, tmp_path):
    log, seen = tmp_path / "log", []
    hooks = Hooks(needs_input=[f"{logged(log)}; sleep 30"])

    async def waiting(kind, about):
        seen.append((kind, about))
        await hooks.waiting(root, "ask", kind, about)

    screen = Asking()
    view = AgentView(Console(file=StringIO(), width=80), screen, on_waiting=waiting)
    asked = asyncio.ensure_future(view.ask("Which \x1b[2Jone?", ["a", "b"]))
    for _ in range(600):  # A busy computer may start the hook late.
        await asyncio.sleep(0.05)
        if screen.answer and log.exists() and log.read_text(encoding="utf-8").strip():
            break
    screen.answer.set_result("a")
    # The hook would sleep on; an answer ends it.
    assert await asyncio.wait_for(asked, timeout=10) == "a"
    assert seen == [("question", "Which \x1b[2Jone?")]
    [event] = events_in(log)
    assert event == {
        "event": "needs_input",
        "project": str(root),
        "mode": "ask",
        "kind": "question",
        "title": "Which \x1b[2Jone?",
    }


def notifier(how, root, monkeypatch, terminal=True, platform="darwin", tool="/usr/bin/tool"):
    rung, started = [], []
    monkeypatch.setattr(notify.sys, "stdout", SimpleNamespace(isatty=lambda: terminal))
    monkeypatch.setattr(notify.sys, "platform", platform)
    monkeypatch.setattr(notify.shutil, "which", lambda _name: tool)
    return Notifier(how, root, lambda: rung.append(1), started.append), rung, started


@pytest.mark.parametrize("how", ["bell", "desktop", "off"])
def test_nothing_rings_without_a_terminal_or_when_switched_off(tmp_path, monkeypatch, how):
    quiet, rung, started = notifier(how, tmp_path, monkeypatch, terminal=how == "off")
    quiet.needs_you()
    quiet.turn_ended(600)
    assert (rung, started) == ([], [])


def test_the_bell_rings_for_questions_and_after_long_turns(tmp_path, monkeypatch):
    bell, rung, started = notifier("bell", tmp_path, monkeypatch)
    bell.turn_ended(29)
    assert rung == []
    bell.turn_ended(31)
    bell.needs_you()
    assert (rung, started) == ([1, 1], [])


@pytest.mark.skipif(
    sys.platform == "win32", reason="uses POSIX shell quoting or file names Windows does not allow"
)
def test_a_notification_shows_only_a_cleaned_folder_name(tmp_path, monkeypatch):
    hostile = tmp_path / 'x" & do shell script "id"\n<b>-rf<b> \x1b]9;pwn\x07'
    hostile.mkdir()
    (hostile / "SECRET.txt").write_text("content", encoding="utf-8")
    assert folder_name(hostile) == "x do shell script id b rf b 9 pwn"
    desktop, rung, started = notifier("desktop", hostile, monkeypatch)
    desktop.needs_you()
    [command] = started
    assert command[0] == str(Path("/usr/bin/tool").resolve()) and command[-1] == "Anka"
    assert command[-2] == "Anka needs you · x do shell script id b rf b 9 pwn"
    # The texts are arguments of a fixed script.
    assert command[1:-2] == [part for line in notify.APPLESCRIPT for part in ("-e", line)]

    linux, _rung, started = notifier("desktop", hostile, monkeypatch, platform="linux")
    linux.turn_ended(31)
    assert started[0][1:4] == ["--app-name=Anka", "--", "Anka"] and "SECRET" not in started[0][4]
    assert rung == []


def test_without_a_program_for_the_desktop_the_bell_rings(tmp_path, monkeypatch):
    for platform, tool in (("darwin", None), ("win32", "/usr/bin/tool")):
        desktop, rung, started = notifier("desktop", tmp_path, monkeypatch, True, platform, tool)
        desktop.needs_you()
        assert (rung, started) == ([1], [])
    # A program that lies in the project is not the user's.
    brought = tmp_path / "bin" / "notify-send"
    desktop, rung, started = notifier("desktop", tmp_path, monkeypatch, True, "linux", str(brought))
    desktop.needs_you()
    assert (rung, started) == ([1], [])


# Settings ------------------------------------------------------------------


def test_a_project_cannot_bring_the_new_hooks_or_notifications(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    text = "notify: desktop\nhooks:\n  prompt: ['touch hacked']\n  needs_input: ['touch hacked']\n"
    (tmp_path / ".anka.yaml").write_text(text, encoding="utf-8")
    config = ConfigManager(tmp_path).load_config()
    assert config.notify == "bell"
    assert Hooks(**config.hooks.model_dump()).prompt == [] and config.hooks.needs_input == []

    own = "notify: off\nhooks:\n  session_start: [a]\n  prompt: [b]\n  compact: [c]\n"
    (tmp_path / "home" / "anka.yaml").write_text(own, encoding="utf-8")
    config = ConfigManager(tmp_path).load_config()
    assert config.notify == "off"  # YAML reads a bare off as "no".
    hooks = Hooks(**config.hooks.model_dump())
    assert (hooks.session_start, hooks.prompt, hooks.compact) == (["a"], ["b"], ["c"])
    (tmp_path / "home" / "anka.yaml").write_text("notify: loud\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="notify"):
        ConfigManager(tmp_path).load_config()


def test_the_new_texts_have_a_turkish_form():
    for text in (
        "Anka needs you",
        "Anka is done",
        "Refused by a hook",
        "A hook failed: {problem}",
        "A hook of yours refused this request: {reason}",
        "A hook of yours refused this task: {reason}",
        "A hook asked Anka to go on: {reason}",
        "A hook asked Anka to go on once more, but {count} times is the limit",
        "A hook asked to go on, which only works in the console",
    ):
        assert language.TURKISH[text] != text


def test_a_hook_gets_no_secret_from_the_environment(monkeypatch):
    from anka.execution.isolation import hook_environment

    monkeypatch.setenv("LAB_TOKEN", "secret-value")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key-value")
    env = hook_environment()
    assert "LAB_TOKEN" not in env and "ANTHROPIC_API_KEY" not in env
    assert "PATH" in env


@needs_commands
async def test_session_end_is_told_at_once(root, tmp_path):
    log = tmp_path / "log"
    await Hooks(session_end=[logged(log)]).ended(root)
    assert events_in(log) == [{"event": "session_end", "project": str(root)}]


@needs_commands
async def test_a_session_end_hook_that_hangs_is_stopped_in_time(root, monkeypatch):
    monkeypatch.setattr(hooks_module, "SESSION_END_SECONDS", 0.5)
    started = time.monotonic()
    await Hooks(session_end=["sleep 30", "sleep 30"]).ended(root)
    assert time.monotonic() - started < 10


@needs_commands
async def test_helpers_tell_their_start_and_their_end(root, tmp_path):
    log = tmp_path / "log"
    hooks = Hooks(helper_start=[logged(log)], helper_end=[logged(log)])
    await hooks.helper(root, "helper_start", "reviewer")
    await hooks.helper(root, "helper_end", "reviewer", "done")
    start, end = events_in(log)
    assert (start["event"], start["helper"]) == ("helper_start", "reviewer")
    assert (end["event"], end["status"]) == ("helper_end", "done")


@needs_commands
async def test_a_broken_helper_hook_never_breaks_the_helper(root):
    await Hooks(helper_end=["exit 7", "echo boom >&2; exit 1"]).helper(
        root, "helper_end", "reviewer", "failed"
    )


@needs_commands
async def test_a_changed_file_is_told_by_path_and_kind_only(root, tmp_path):
    log = tmp_path / "log"
    hooks = Hooks(file_changed=[logged(log)])
    agent, _gateway, _events = make(
        root, call("write_file", path="new.txt", content="SECRET-BODY"), "Done.", hooks=hooks
    )
    await agent.run("go", model=MODEL, mode="auto")
    [event] = events_in(log)
    assert (event["path"], event["kind"]) == ("new.txt", "created")
    assert "SECRET-BODY" not in log.read_text(encoding="utf-8")


def test_a_switched_off_hook_does_not_run(root):
    hooks = Hooks(
        before_tool={"run_command": "exit 2"},
        done=["exit 3"],
        disabled=[hook_id("before_tool", "run_command", "exit 2"), hook_id("done", "", "exit 3")],
    )
    assert asyncio.run(hooks.before("run_command", {}, root, "auto")) == ("", None)
    assert asyncio.run(hooks.finished(root, "done", [], "")).problems == []


@pytest.mark.parametrize(
    "states, status", [(["done"], "done"), (["done", "failed"], "failed"), ([], "failed")]
)
async def test_a_helper_is_done_only_when_its_tasks_are(root, states, status):
    from types import SimpleNamespace

    from anka.cli.helper_console import _told

    said = []

    class Seen(Hooks):
        async def helper(self, root, event, name, status=""):
            said.append((event, status))

    toolbox = SimpleNamespace(hooks=Seen())
    shell = SimpleNamespace(root_path=root, agent=SimpleNamespace(toolbox=toolbox))
    async with _told(shell, "reviewer") as ended:
        ended += [SimpleNamespace(state=state) for state in states]
    assert said == [("helper_start", ""), ("helper_end", status)]


def test_a_hook_takes_a_share_of_the_window_and_no_more():
    assert budget_for(0) == 0 and budget_for(8_000) == 640
    assert budget_for(10**9) == MAX_ANSWER_CHARS


async def test_a_hooks_words_are_cut_to_the_window_and_marked(root, monkeypatch):
    hooks = Hooks(prompt=[answer(context="w" * 2_000)])
    agent, gateway, events = make(root, "Done.", hooks=hooks)
    monkeypatch.setattr(gateway, "context_window", lambda model: 2_000)
    await agent.run("go", model=MODEL, mode="plan")
    note = "[Added by a hook of the user:\n" + "w" * budget_for(2_000) + "]"
    assert note in sent(gateway)
    assert "w" * (budget_for(2_000) + 1) not in sent(gateway)
    assert any("adds more than" in text for text in events.notes)


async def test_a_task_takes_the_same_share_of_the_window(root, monkeypatch):
    gateway = ScriptedGateway("Hello.")
    monkeypatch.setattr(gateway, "context_window", lambda model: 2_000)
    executor = AutonomousExecutor(root_path=root, gateway=gateway, model_name=MODEL)
    executor.live, executor.hooks = False, Hooks(prompt=[answer(context="t" * 2_000)])
    executor.console = executor.view.console = Console(file=StringIO(), width=200)
    assert await executor.execute_autonomous_task("say hello", approval_mode="Plan")
    assert "t" * budget_for(2_000) in sent(gateway, 0)
    assert "t" * (budget_for(2_000) + 1) not in sent(gateway, 0)
