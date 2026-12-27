# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The agent loop with a scripted model, real files, and the real sandbox."""

import asyncio
import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from anka.agent import Agent, AgentEvents, Decision, engine
from anka.agent.choices import Choice, from_dicts
from anka.agent.permissions import Permissions, command_rule
from anka.conversation.session import SessionManager
from anka.execution.checkpoint import CheckpointStore
from anka.execution.isolation import commands_isolated, isolation_available
from anka.execution.validation import ValidationStatus, WorkspaceValidator
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, ScriptedGateway, call

needs_sandbox = pytest.mark.skipif(not isolation_available(), reason="no sandbox")
# On Windows, only Python tests run in the sandbox.
needs_commands = pytest.mark.skipif(not commands_isolated(), reason="no sandbox for commands")


@dataclass
class Recorder(AgentEvents):
    answers: list = field(default_factory=list)
    typed: list = field(default_factory=list)
    asked: list = field(default_factory=list)
    reports: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    steps: list = field(default_factory=list)

    async def approve(self, request):
        self.asked.append(request)
        return self.answers.pop(0)

    def take_messages(self):
        typed, self.typed = self.typed, []
        return typed

    def tests(self, report, _attempt):
        self.reports.append(report)

    def notice(self, text):
        self.notes.append(text)

    def plan(self, steps):
        self.steps = list(steps)


YES, NO = Decision(True), Decision(False)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "tests").mkdir(parents=True)
    (root / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    (root / "tests" / "test_cart.py").write_text(
        "from cart import total\n\n\ndef test_total():\n    assert total([2, 3]) == 5\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def make(project, *replies, answers=(), window=100_000, validate=False, **options):
    events = Recorder(answers=list(answers))
    gateway = ScriptedGateway(*replies, window=window)
    validator = WorkspaceValidator(project, timeout_seconds=60) if validate else None
    return Agent(gateway, project, events, validator=validator, **options), gateway, events


GOOD_EDIT = call("edit_file", path="cart.py", old_text="return 0", new_text="return sum(items)")


async def test_reads_edits_and_undoes_after_approval(project):
    agent, gateway, events = make(
        project, call("read_file", path="cart.py"), GOOD_EDIT, "Fixed.", answers=[YES]
    )
    report = await agent.run("fix it", model=MODEL)
    assert (report.status, report.changed, report.text) == ("done", ["cart.py"], "Fixed.")
    assert events.asked[0].change.content.endswith("return sum(items)\n")
    assert "1: def total" in gateway.results()[0]
    CheckpointStore(project).undo()
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")


async def test_declining_ends_the_turn_and_changes_nothing(project):
    agent, gateway, _events = make(project, [GOOD_EDIT, GOOD_EDIT], "never sent", answers=[NO])
    report = await agent.run("fix it", model=MODEL)
    assert report.status == "declined" and not report.changed
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    # Every call has a result, or providers would reject the next request.
    results = [item for item in agent.messages if item.role is MessageRole.TOOL]
    assert len(results) == 2 and len(gateway.requests) == 1


async def test_plan_mode_never_changes_anything(project):
    agent, gateway, events = make(
        project,
        GOOD_EDIT,
        call("write_file", path="new.py", content="x = 1"),
        call("run_command", command="touch made.txt", access="write"),
        call("run_command", command="touch made.txt"),
        "The plan.",
    )
    report = await agent.run("fix it", model=MODEL, mode="plan")
    assert not report.changed and not events.asked
    assert not (project / "made.txt").exists() and not (project / "new.py").exists()
    # Without a sandbox, even the harmless command is refused.
    refused = 3 if commands_isolated() else 4
    assert sum("plan mode" in item for item in gateway.results()) == refused


@needs_sandbox
async def test_failing_tests_are_sent_back_until_they_pass(project):
    wrong = call("edit_file", path="cart.py", old_text="return 0", new_text="return len(items)")
    right = call("edit_file", path="cart.py", old_text="len(", new_text="sum(")
    # The project's test fails before the change too, so make it pass first.
    (project / "tests" / "test_cart.py").write_text(
        "from cart import total\n\n\ndef test_empty():\n    assert total([]) == 0\n\n\n"
        "def test_type():\n    assert total([7]) in (0, 7)\n",
        encoding="utf-8",
    )
    agent, gateway, events = make(project, wrong, "Done.", right, "Really done.", validate=True)
    report = await agent.run("sum the items", model=MODEL, mode="auto")
    assert [item.status for item in events.reports] == [
        ValidationStatus.FAILED,
        ValidationStatus.PASSED,
    ]
    assert report.validation.status is ValidationStatus.PASSED
    assert "Automatic check" in gateway.requests[2].messages[-1].content


@needs_sandbox
async def test_failures_from_before_are_not_blamed_on_the_change(project):
    agent, _gateway, events = make(
        project, call("write_file", path="hello.py", content="print(1)"), "Done.", validate=True
    )
    await agent.run("write a script", model=MODEL, mode="auto")
    assert events.reports[0].status is ValidationStatus.NOT_RUN
    assert "before this change" in events.reports[0].reason


@needs_commands
async def test_commands_are_sandboxed_and_their_changes_can_be_undone(project, tmp_path):
    (project / ".env").write_text("SECRET=hunter2", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    agent, gateway, _events = make(
        project,
        call("run_command", command="cat .env; ls ../"),
        call("run_command", command=f"echo x > {outside}; echo y > .git/hooks/post-commit"),
        call("run_command", command="echo changed > cart.py; echo new > made.txt; rm tests/*.py"),
        "Done.",
    )
    report = await agent.run("write made.txt", model=MODEL, mode="auto")
    results = gateway.results()
    assert "hunter2" not in results[0]
    assert not outside.exists() and not (project / ".git/hooks/post-commit").exists()
    assert "sandbox may be the reason" in results[1]
    assert sorted(report.changed) == ["cart.py", "made.txt", "tests/test_cart.py"]
    CheckpointStore(project).undo()
    assert "return 0" in (project / "cart.py").read_text(encoding="utf-8")
    assert (project / "tests/test_cart.py").exists() and not (project / "made.txt").exists()


@needs_sandbox
async def test_wider_access_is_asked_for_and_can_be_remembered(project):
    command = call("run_command", command="echo hi", access="full")
    agent, _gateway, events = make(
        project, command, command, "Done.", answers=[Decision(True, always=True)]
    )
    await agent.run("go", model=MODEL, mode="auto")
    assert len(events.asked) == 1 and "Outside the sandbox" in events.asked[0].detail
    assert Permissions(project).allows("full:echo hi")
    assert not Permissions(project.parent).allows("full:echo hi")
    assert not list(project.rglob("*permissions*"))


def test_remembered_rules_never_cover_more_than_they_say():
    assert command_rule("npm test -- --watch", "write") == "write:npm test *"
    assert command_rule("npm run build", "full") == "full:npm run build *"
    for command in (
        "npm test; rm -rf /",
        "npm test $(id)",
        "npm install left-pad",
        "git push origin main",
        "python -c 1",
        "make $X",
    ):
        assert command_rule(command, "full") == f"full:{command}"


async def test_paths_outside_and_secrets_are_refused(project):
    (project / ".env").write_text("SECRET=1", encoding="utf-8")
    attempts = [
        call("read_file", path=".env"),
        call("read_file", path="/etc/hosts"),
        call("write_file", path="../evil.txt", content="x"),
        call("write_file", path=".git/config", content="x"),
        call("write_file", path=".GIT/hooks/pre-commit", content="x"),
        call("delete_file", path="."),
        call("fetch_url", url="file:///etc/hosts"),
        call("read_file", path="crt.py"),
        call("nonsense"),
        call("read_file"),
    ]
    agent, gateway, events = make(project, attempts, "Done.")
    await agent.run("go", model=MODEL, mode="auto")
    results = gateway.results()
    assert len(results) == len(attempts) and all(item.startswith("Error:") for item in results)
    assert "Similar: cart.py" in results[7]
    assert not events.asked


async def test_edits_forgive_whitespace_but_not_ambiguity(project):
    target = project / "app.py"
    target.write_text("class A:\n    def f(self):\n        return 1\n\n\nx = 1\nx = 1\n")
    agent, gateway, _events = make(
        project,
        [
            call(
                "edit_file",
                path="app.py",
                old_text="def f(self):\n    return 1",
                new_text="def f(self):\n    return 2",
            ),
            call("edit_file", path="app.py", old_text="x = 1", new_text="x = 2"),
            call("edit_file", path="app.py", old_text="6: x = 1\n7: x = 1", new_text="y = 3"),
            call("edit_file", path="app.py", old_text="retrn 2", new_text="z"),
            call("write_file", path="cart.py", content="x"),
        ],
        "Done.",
    )
    await agent.run("go", model=MODEL, mode="auto")
    results = gateway.results()
    text = target.read_text(encoding="utf-8")
    assert text == "class A:\n    def f(self):\n        return 2\n\n\ny = 3\n"
    assert "occurs 2 times" in results[1]
    assert "closest part" in results[3]
    assert "read it first" in results[4]


async def test_line_endings_and_syntax_errors(project):
    (project / "win.py").write_bytes(b"a = 1\r\nb = 2\r\n")
    agent, gateway, _events = make(
        project, call("edit_file", path="win.py", old_text="b = 2", new_text="b = ("), "Done."
    )
    await agent.run("go", model=MODEL, mode="auto")
    assert (project / "win.py").read_bytes() == b"a = 1\r\nb = (\r\n"
    assert "syntax error" in gateway.results()[0]


async def test_messages_typed_meanwhile_reach_the_model(project):
    agent, gateway, events = make(project, call("list_files"), "Done.", "Also done.")
    events.typed = ["use tabs"]
    await agent.run("go", model=MODEL)
    sent = [item.content for item in gateway.requests[0].messages]
    assert sent[:2] == ["go", "use tabs"]
    assert sent[2].startswith("[Note: the user wrote this while you were working.")


async def test_interruption_keeps_a_valid_conversation(project):
    started = asyncio.Event()

    class Waiting(Recorder):
        async def approve(self, _request):
            started.set()
            await asyncio.sleep(60)

    agent, gateway, _events = make(project, GOOD_EDIT, "Second answer.")
    agent.events = agent.toolbox.events = Waiting()
    task = asyncio.ensure_future(agent.run("fix", model=MODEL))
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert agent.messages[-1].role is MessageRole.TOOL
    await agent.run("and now?", model=MODEL)
    assert gateway.requests[-1].messages[-1].content == "and now?"


async def test_conversations_continue_after_a_restart(project):
    agent, _gateway, _events = make(project, call("read_file", path="cart.py"), "It sums.")
    await agent.run("what is this?", model=MODEL)
    session = SessionManager().list_sessions()[0]
    assert session.workspace == str(project)
    later, gateway, _events = make(project, "Yes.")
    assert later.resume(session.session_id) == 1
    await later.run("sure?", model=MODEL)
    roles = [item.role.value for item in gateway.requests[0].messages]
    assert roles == ["user", "assistant", "tool", "assistant", "user"]


async def test_long_conversations_are_summarized(project):
    summary = "The summary: the first question was answered in full."
    agent, gateway, events = make(project, "x" * 4_000, summary, "Answer.", window=1_000)
    await agent.run("first", model=MODEL)
    await agent.run("second question", model=MODEL)
    sent = gateway.requests[-1].messages
    assert len(sent) == 1
    assert summary in sent[0].content and "second question" in sent[0].content
    assert events.notes


async def test_models_without_native_tools_use_text(project):
    def text_call(request):
        assert not request.tools and "TOOL {" in request.system_prompt
        return 'Reading.\nTOOL {"name": "read_file", "arguments": {"path": "cart.py"}}'

    agent, gateway, _events = make(
        project, RuntimeError("m does not support tools"), text_call, "It sums."
    )
    report = await agent.run("what?", model=MODEL)
    assert report.text == "It sums."
    assert "Result of read_file" in gateway.requests[-1].messages[-1].content
    assert all(item.role is not MessageRole.TOOL for item in gateway.requests[-1].messages)


async def test_runaway_models_and_budgets_stop(project):
    agent, gateway, events = make(project, *[call("list_files")] * 10)
    assert (await agent.run("go", model=MODEL)).status == "stopped"
    # The fifth same result gets a note first; the sixth stops.
    assert len(gateway.requests) == 6 and "keeps making the same call" in events.notes[-1]
    agent, _gateway, _events = make(project, "x", max_budget_usd=0.0)
    with pytest.raises(RuntimeError, match="budget"):
        await agent.run("go", model=MODEL)


async def test_changed_history_errors_drop_signed_reasoning(project):
    agent, gateway, _events = make(
        project, "One.", RuntimeError("thinking block is bound to a different conversation"), "Two."
    )
    await agent.run("a", model=MODEL)
    agent.messages[-1].metadata["native"] = {"provider": "anthropic", "content": []}
    assert (await agent.run("b", model=MODEL)).text == "Two."
    assert all("native" not in item.metadata for item in agent.messages)


async def test_project_instructions_and_stored_sessions(project):
    (project / "AGENTS.md").write_text("Always use tabs.", encoding="utf-8")
    agent, gateway, _events = make(project, "Ok.")
    await agent.run("hi", model=MODEL)
    assert "Always use tabs." in gateway.requests[0].system_prompt
    stored = next(Path(SessionManager().storage_dir).glob("session-*.json"))
    assert json.loads(stored.read_text(encoding="utf-8"))["messages"][0]["content"] == "hi"


def markup(*parameters, end=True):
    mark = "\u200b\uff5cDSML\uff5c"
    lines = [f"Fixing.\n<{mark} calls>", f'<{mark} invoke name="edit_file">']
    lines += [
        f'<{mark} parameter name="{name}" string="{kind}">{value}<\u200b/\uff5cDSML\uff5c parameter>'
        for name, kind, value in parameters
    ]
    return "\n".join(lines + ["<\u200b/\uff5cDSML\uff5c invoke>"] * end)


@pytest.mark.parametrize(
    "parameters",
    [
        [("arguments", "false", json.dumps(GOOD_EDIT[1]))],
        [(name, "true", value) for name, value in GOOD_EDIT[1].items()],
    ],
)
async def test_calls_in_a_models_own_markup_are_understood(project, parameters):
    agent, gateway, _events = make(
        project, call("read_file", path="cart.py"), markup(*parameters), "Done.", answers=[YES]
    )
    await agent.run("fix", model=MODEL)
    assert "return sum(items)" in (project / "cart.py").read_text(encoding="utf-8")
    assert "Fixing." in [item.content for item in gateway.requests[-1].messages]


async def test_half_a_call_in_markup_changes_nothing(project):
    parameters = [(name, "true", value) for name, value in GOOD_EDIT[1].items()]
    agent, gateway, events = make(
        project, call("read_file", path="cart.py"), markup(*parameters, end=False), "Sorry."
    )
    await agent.run("fix", model=MODEL)
    assert "cut off" in gateway.results()[-1] and not events.asked


async def test_a_replaced_model_is_named_once(project):
    def busy(request):
        request.on_stream("replaced", "llama3:8b")
        return call("read_file", path="cart.py")

    def busy_again(request):
        request.on_stream("replaced", "llama3:8b")
        return "Done."

    agent, _gateway, events = make(project, busy, busy_again)
    await agent.run("look", model=MODEL)
    assert [note for note in events.notes if "llama3:8b answers instead" in note] == events.notes
    assert len(events.notes) == 1


async def test_ignored_files_are_only_open_to_who_wrote_them(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("gen/\n", encoding="utf-8")
    (tmp_path / "gen").mkdir()
    (tmp_path / "gen" / "private.py").write_text("x = 1\n", encoding="utf-8")
    steps = [
        call("write_file", path="gen/own.py", content="x = 1\n"),
        call("edit_file", path="gen/own.py", old_text="x = 1", new_text="x = 2"),
        call("edit_file", path="gen/private.py", old_text="x = 1", new_text="x = 2"),
    ]
    agent, gateway, _events = make(tmp_path, steps, "Done.")
    await agent.run("go", model=MODEL, mode="auto")
    assert (tmp_path / "gen" / "own.py").read_text(encoding="utf-8") == "x = 2\n"
    assert "ignored by Git" in gateway.results()[2]


def test_local_models_are_known_by_both_ways_to_write_them():
    assert engine._is_local("qwen3:4b") and engine._is_local("ollama/qwen3:4b")
    assert not engine._is_local("qwen/qwen3-coder:free")


REPORTED = call(
    "note_choice",
    question="What does an empty total mean?",
    chosen="Empty lists count as zero",
    other="raise an error",
    path="cart.py",
    line=1,
)


async def test_a_choice_the_model_reports_is_kept_with_the_task(project):
    agent, gateway, _events = make(project, [REPORTED, GOOD_EDIT], "Fixed.", answers=[YES])
    report = await agent.run("fix it", model=MODEL)
    assert report.choices == [
        Choice(
            "What does an empty total mean?",
            "Empty lists count as zero",
            "raise an error",
            "cart.py",
            1,
        )
    ]
    assert len(gateway.requests) == 2  # One reply with both calls, then the answer.


async def test_nothing_is_asked_when_no_choice_is_reported(project):
    agent, gateway, _events = make(project, "Done.")
    report = await agent.run("what is this?", model=MODEL)
    assert report.choices == [] and len(gateway.requests) == 1


async def test_a_choice_outside_the_change_is_not_shown(project):
    other = call("note_choice", question="q?", chosen="c", other="o", path="other.py")
    agent, _gateway, _events = make(project, [other, GOOD_EDIT], "Fixed.", answers=[YES])
    report = await agent.run("fix it", model=MODEL)
    assert report.choices == []


async def test_at_most_five_choices_are_noted_per_task(project):
    many = [call("note_choice", question=f"q{n}?", chosen=f"c{n}", other="o") for n in range(6)]
    write = call("write_file", path="new.txt", content="x")
    agent, gateway, _events = make(project, many, write, "Done.", answers=[YES])
    report = await agent.run("make a file", model=MODEL)
    assert len(report.choices) == 5
    assert "at most 5 choices" in "".join(gateway.results())


async def test_choices_stay_with_the_conversation_after_a_restart(project):
    agent, _gateway, _events = make(project, [REPORTED, GOOD_EDIT], "Fixed.", answers=[YES])
    await agent.run("fix it", model=MODEL)
    session_id = agent.sessions.get_or_create_session().session_id
    stored = SessionManager(storage_dir=agent.sessions.storage_dir).get_or_create_session(
        session_id
    )
    assert from_dicts(stored.turns[-1].choices)[0].chosen == "Empty lists count as zero"
