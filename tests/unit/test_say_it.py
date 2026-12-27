# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Requests in the user's own words: the console carries out the command they mean."""

import asyncio
import json
import subprocess
from io import StringIO

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.agent.prompts import CONSOLE_NOTE
from anka.agent.tools import USE_CONSOLE_SPEC
from anka.cli import actions, language
from anka.cli import shell as shell_module
from anka.cli.commands import COMMANDS
from anka.cli.shell import AnkaInteractiveShell
from anka.cli.ui.composer import TerminalComposer
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import GOOD_EDIT, make, project  # noqa: F401


@pytest.fixture
def shell(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(root)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    monkeypatch.setattr(
        shell_module,
        "make_console",
        lambda _file: Console(file=StringIO(), width=120, color_system=None),
    )
    original = TerminalComposer.__init__

    def without_terminal(self, *args, **kwargs):
        with create_pipe_input() as pipe:
            original(self, *args, prompt_input=pipe, prompt_output=DummyOutput(), **kwargs)

    monkeypatch.setattr(TerminalComposer, "__init__", without_terminal)
    console = AnkaInteractiveShell()
    console.state.mode = "ask"
    # A strong model: a small one (such as a local Ollama default) gets its own route first.
    console.model_override = MODEL
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    console.questions = []
    console.answer = ""

    async def choose(title, options, selected=None, **_named):
        console.questions.append((title, [option.value for option in options]))
        return console.answer

    monkeypatch.setattr(console.screen, "choose_async", choose)
    console.ran = []

    def recorder(name):
        async def run(argument):
            console.ran.append((name, argument))

        return run

    for name in ("/usage", "/plan", "/goal", "/undo", "/mode", "/status", "/resume"):
        monkeypatch.setitem(console.handlers, name, recorder(name))

    def run(text):
        console.console.file.seek(0)
        console.console.file.truncate()
        asyncio.run(console.handle(text))
        return console.console.file.getvalue()

    console.run = run
    return console


def asks(gateway_replies, shell):
    shell.agent.gateway = ScriptedGateway(*gateway_replies)


def test_show_runs_at_once_without_a_question(shell):
    asks([[call("use_console", action="usage")]], shell)
    shell.run("how much did I spend?")
    assert shell.ran == [("/usage", "")]
    assert shell.questions == []


def test_work_runs_its_command_with_the_argument_and_no_question(shell):
    asks([[call("use_console", action="plan", argument="fix the parser")]], shell)
    shell.run("plan it first, do not touch anything")
    assert shell.ran == [("/plan", "fix the parser")]
    assert shell.questions == []


def test_ask_shows_the_whole_command_and_a_yes_runs_it(shell):
    asks([[call("use_console", action="goal", argument="pytest -q -- make it pass")]], shell)
    shell.answer = "yes"
    shell.run("keep at it until the tests pass")
    title, options = shell.questions[0]
    assert title == "Carry out /goal pytest -q -- make it pass?"
    assert options == ["", "yes"]  # No is the default.
    assert shell.ran == [("/goal", "pytest -q -- make it pass")]


def test_no_means_nothing_and_the_console_says_so(shell):
    asks([[call("use_console", action="goal", argument="pytest -q -- go on")]], shell)
    shell.answer = ""
    output = shell.run("keep at it until the tests pass")
    assert shell.ran == []
    assert "Nothing was done." in output


def test_undo_as_the_first_call_of_a_typed_request_needs_no_question(shell):
    asks([[call("use_console", action="undo")]], shell)
    shell.run("take back what you just did")
    assert shell.ran == [("/undo", "")]
    assert shell.questions == []


def test_undo_after_reading_a_file_still_asks(shell):
    asks(
        [[call("read_file", path="a.txt")], [call("use_console", action="undo")]],
        shell,
    )
    shell.answer = ""
    shell.run("take back what you just did")
    assert shell.questions and shell.questions[0][0] == "Carry out /undo?"
    assert shell.ran == []


def test_mode_plan_first_needs_no_question_and_mode_auto_always_asks(shell):
    asks([[call("use_console", action="mode_plan")]], shell)
    shell.run("only plan from now on")
    assert shell.ran == [("/mode", "plan")]
    assert shell.questions == []
    asks([[call("use_console", action="mode_auto")]], shell)
    shell.answer = ""
    shell.run("edit freely")
    assert shell.questions[0][0] == "Carry out /mode auto?"
    assert shell.ran == [("/mode", "plan")]


def test_one_action_per_request(shell):
    asks(
        [[call("use_console", action="status"), call("use_console", action="usage")], "Sure."],
        shell,
    )
    shell.run("status and usage")
    assert shell.ran == [("/status", "")]
    shell.run("next")
    assert any("one console action per request" in text for text in shell.agent.gateway.results())


def test_the_action_runs_after_the_reply_and_the_next_request_is_valid(shell):
    asks([[call("use_console", action="usage")], "Sure."], shell)
    shell.run("how much did I spend?")
    assert shell.ran == [("/usage", "")]
    shell.run("and now?")
    results = shell.agent.gateway.results()
    assert results and results[0].startswith("Will run when this reply ends: /usage")


def test_unknown_action_and_bad_arguments_are_refused(shell):
    asks(
        [
            [call("use_console", action="delete_everything")],
            [call("use_console", action="plan", argument="x" * 301)],
            [call("use_console", action="plan", argument="one\ntwo")],
            "Sorry.",
        ],
        shell,
    )
    shell.run("do it")
    text = "\n".join(shell.agent.gateway.results())
    assert "unknown action" in text and "longer than 300" in text and "one line" in text
    assert shell.ran == []


def test_only_the_users_own_words_can_ask_for_an_action(shell):
    wanted = [call("use_console", action="usage")]
    asks(["Done.", wanted, "Done.", wanted, "Done."], shell)
    shell.run("write a test")
    shell._automatic.add("keep the timer going")
    shell.run("keep the timer going")  # Sent by /loop.
    asyncio.run(shell._run_agent("work on the goal"))  # Sent by a command.
    assert shell.ran == []
    text = "\n".join(shell.agent.gateway.results())
    assert text.count("only a request the user typed") == 2
    # The tools and the prompt stay the same, or the provider's cache would be lost each time.
    requests = shell.agent.gateway.requests
    assert len({json.dumps(item.tools, sort_keys=True) for item in requests}) == 1
    assert len({item.system_prompt for item in requests}) == 1


def test_try_again_and_copy_are_about_what_came_before(shell):
    asks(["The first answer.", [call("use_console", action="retry")], "Again."], shell)
    shell.run("explain the cart")
    shell.run("try that again")
    asked = shell.agent.gateway.requests[-1].messages
    assert "explain the cart" in json.dumps(asked, default=str)
    assert shell.last_request[0] == "explain the cart"
    assert [point.request for point in shell.agent.points] == ["explain the cart"] * 2


def test_undo_in_plain_words_takes_the_last_change_back(shell, monkeypatch):
    monkeypatch.setitem(shell.handlers, "/undo", shell._command_undo)
    shell.state.mode = "auto"
    write = [call("write_file", path="new.txt", content="hello\n")]
    asks([write, "Done.", [call("use_console", action="undo")]], shell)
    shell.run("make new.txt")
    assert (shell.root_path / "new.txt").exists()
    shell.run("take back what you just did")
    assert not (shell.root_path / "new.txt").exists() and shell.questions == []


def test_comments_of_strangers_are_not_the_models_choice():
    assert actions.problem("comments", "7 everyone") and actions.problem("comments", "everyone")
    assert not actions.problem("comments", "#7") and not actions.problem("comments", "")


def test_asked_and_declined_runs_nothing(shell):
    asks([[call("use_console", action="resume")]], shell)
    shell.answer = ""
    shell.run("go back to the other chat")
    assert shell.ran == [] and shell.questions


def test_turkish_question_is_shown_in_turkish(shell, monkeypatch):
    monkeypatch.setattr(language._Current, "code", "tr")
    asks([[call("use_console", action="goal", argument="pytest -q -- go on")]], shell)
    shell.answer = ""
    shell.run("testler geçene kadar devam et")
    assert shell.questions[0][0] == "/goal pytest -q -- go on çalıştırılsın mı?"


def test_every_action_is_an_existing_command(shell):
    for name, action in actions.ACTIONS.items():
        assert action.command in COMMANDS, name
        assert action.kind in (actions.SHOW, actions.WORK, actions.ASK), name
        assert action.command in shell.handlers or action.command in COMMANDS
    assert actions.describe("queue_add", "fix it") == "/queue add fix it"
    assert actions.describe("export", "../secret") == "/export"
    assert actions.describe("loop_stop", "") == "/loop stop"
    assert set(actions.FREE_FIRST) <= set(actions.ACTIONS)


def test_the_tool_stays_short_for_every_request(shell):
    size = len(json.dumps(USE_CONSOLE_SPEC))
    assert size // 4 < 800


def test_help_and_welcome_say_plain_words_are_enough(shell):
    assert "Plain words are enough" in shell.run("/help").splitlines()[0]


def test_offered_only_to_the_console_and_never_to_helpers(project):  # noqa: F811
    agent, gateway, _events = make(project, "Done.", "Done.", "Done.")

    async def go(**options):
        await agent.run("write a test", model=MODEL, mode="auto", **options)
        return gateway.requests[-1]

    plain = asyncio.run(go())
    assert "use_console" not in {spec["name"] for spec in plain.tools}
    agent.toolbox.offer_console = True
    assert CONSOLE_NOTE not in plain.system_prompt
    console = asyncio.run(go(console=True))
    assert "use_console" in {spec["name"] for spec in console.tools}
    assert CONSOLE_NOTE in console.system_prompt
    agent.toolbox.only = ["read_file"]
    helper = asyncio.run(go(console=True))
    assert "use_console" not in {spec["name"] for spec in helper.tools}


def test_a_coding_turn_in_the_console_is_unchanged(project):  # noqa: F811
    agent, gateway, _events = make(project, GOOD_EDIT, "Done.")
    report = asyncio.run(agent.run("make total sum", model=MODEL, mode="auto", console=True))
    assert report.console is None
    assert "return sum(items)" in (project / "cart.py").read_text(encoding="utf-8")


def test_a_goal_needs_what_must_be_true_or_its_command():
    assert not actions.problem("goal", "keep going until the tests pass")
    assert actions.problem("goal", " -- fix them") and actions.problem("goal", "")
    assert not actions.problem("goal", "pytest -q -- fix them")


def test_a_loop_needs_its_interval_and_its_request():
    for wrong in ("", "5m", "run the tests", "5s run the tests"):
        assert "loop needs" in actions.problem("loop", wrong), wrong
    assert not actions.problem("loop", "10m run the tests")


def test_after_reading_something_every_change_is_asked_about(shell):
    read = [call("read_file", path="a.txt")]
    asks([read, [call("use_console", action="plan", argument="x")]], shell)
    shell.run("what does a.txt say")
    assert shell.questions and shell.ran == []
    asks([read, [call("use_console", action="usage")]], shell)
    shell.run("what does a.txt say now")
    assert shell.ran == [("/usage", "")] and len(shell.questions) == 1


def test_the_console_lists_the_choices_and_changes_one_on_the_users_word(shell, monkeypatch):
    shell.state.mode = "auto"
    shell.agent.gateway = ScriptedGateway(
        [
            call(
                "note_choice",
                question="What is in an empty file?",
                chosen="An empty line",
                other="nothing at all",
                path="made.txt",
            ),
            call("write_file", path="made.txt", content="x"),
        ],
        "Made it.",
        "Changed it.",
    )
    printed = shell.run("make a file")
    assert "Decided for you:" in printed
    assert "1. An empty line (other option: nothing at all) - made.txt" in printed
    assert "1. An empty line" in shell.run("/choices")
    assert "Changed it." in shell.run("/choices 1")
    request = shell.agent.gateway.requests[-1].messages[-1].content
    assert request.startswith('You chose this: "An empty line". Do this instead: "nothing at all".')
    assert "What is in an empty file?" not in request  # The user was not shown the question.
    # Saying it is a request of its own, and must not hide the list it is about.
    shell.agent.gateway = ScriptedGateway(
        [call("use_console", action="choice", argument="1")], "Changed it again."
    )
    assert "Changed it again." in shell.run("change the first one")
    assert "There is no choice" not in shell.run("/choices")
    with pytest.raises(RuntimeError, match="no choice 9"):
        shell.run("/choices 9")


def test_update_the_spec_in_plain_words_reaches_the_spec_update(shell, monkeypatch):
    seen = []

    async def update(name):
        seen.append(name)

    monkeypatch.setattr(shell, "_spec_update", update)
    asks([[call("use_console", action="spec", argument="update cart")]], shell)
    shell.run("update the spec cart, I changed a requirement")
    assert seen == ["cart"] and shell.questions == []
