# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Console behavior, driven through its real command dispatch."""

import asyncio
import contextlib
import importlib
import os
import stat
import subprocess
import sys
import time
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from prompt_toolkit.input import DummyInput, create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.agent.engine import RewindPoint
from anka.agent.notes import Notes
from anka.agent.tools import ToolOutcome
from anka.cli import shell as shell_module
from anka.cli import ways, worktree
from anka.cli.commands import COMMAND_LIST, COMMANDS, COMMON
from anka.cli.shell import AnkaInteractiveShell, ExitConsole
from anka.cli.ui.agent_view import AgentView
from anka.cli.ui.composer import ComposerState, TerminalComposer
from anka.cli.ui.mascot import BODIES, MOODS, WIDTH, pixels
from anka.cli.ui.mascot import COLORS as PIXELS
from anka.cli.ui.palette import LOOK
from anka.cli.ui.plan import PlanRenderer
from anka.cli.ui.select import Option
from anka.conversation.session import ConversationTurn
from anka.execution.changes import FileChange
from anka.execution.validation import ValidationReport, ValidationStatus, WorkspaceValidator
from anka.gateway import GatewayResponse, free, resolve_default_model, router
from anka.github import FailedChecks
from anka.workspace import config_root
from tests.scripted import ScriptedGateway, call

PASSED = ValidationReport(ValidationStatus.PASSED, "", ["pytest"])


@pytest.fixture
def console_shell(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    # Rich output is recorded; prompt_toolkit stays away from the test terminal.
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
    shell = AnkaInteractiveShell()
    # A strong model: a small default, such as a local one, would be asked about each request first.
    shell.model_override = "scripted"

    def run_in_git(text):
        subprocess.run(["git", "init", "-q"], check=True)
        return run(text)

    def run(text):
        shell.console.file.seek(0)
        shell.console.file.truncate()
        asyncio.run(shell.handle(text))
        return shell.console.file.getvalue()

    shell.run, shell.run_in_git = run, run_in_git
    return shell


def test_every_command_has_a_handler_and_help(console_shell):
    help_text = console_shell.run("/help all")
    for command in COMMAND_LIST:
        assert callable(console_shell.handlers[command.name])
        assert command.name in help_text
    # The old names /source and /folder are typed still, and not listed.
    assert set(COMMANDS) - {command.name for command in COMMAND_LIST} == {"/source", "/folder"}


def test_short_help_lists_the_common_commands_and_says_how_many_more(console_shell):
    help_text = console_shell.run("/help")
    assert "/undo" in help_text and "/plan" not in help_text
    assert f"{len(COMMAND_LIST) - len(COMMON)} more" in help_text


@pytest.mark.parametrize(
    "command",
    ["/status", "/config", "/tools", "/doctor", "/permissions", "/queue", "/usage", "/diff"],
)
def test_information_commands_work_in_an_empty_folder(console_shell, command):
    subprocess.run(["git", "init", "-q"], check=True)
    assert console_shell.run(command).strip()


def test_status_names_the_instruction_files_and_what_they_are_for(console_shell):
    rules = Path(".cursor") / "rules"
    rules.mkdir(parents=True)
    Path("AGENTS.md").write_text("Use tabs.", encoding="utf-8")
    (rules / "py.mdc").write_text("---\nglobs: src/**/*.py\n---\nNo prints.", encoding="utf-8")
    shown = console_shell.run_in_git("/status")
    assert "Instructions" in shown and "AGENTS.md" in shown
    assert ".cursor/rules/py.mdc (src/**/*.py)" in shown
    console_shell.cfg.instructions.others = False
    shown = console_shell.run("/status")
    assert "py.mdc" not in shown and "rule files of other tools are switched off" in shown


@pytest.fixture
def requests(console_shell, monkeypatch):
    """Record what would be sent to the agent."""
    sent = []

    async def run_agent(text, mode="", typed=None, pictures=()):
        sent.append((text, mode))

    monkeypatch.setattr(console_shell, "_run_agent", run_agent)
    return sent


def test_mistyped_command_never_reaches_a_model(console_shell, requests):
    assert "Did you mean /status?" in console_shell.run("/statsu")
    assert "Unknown command" in console_shell.run("/xyzzy")
    assert requests == []


def test_everything_else_goes_to_the_agent(console_shell, requests):
    for text in ("Python nedir?", "hatayı düzelt", "/usr/local/bin eksik"):
        console_shell.run(text)
        assert requests[-1] == (text, "")
    assert "No uncommitted" in console_shell.run_in_git("/review")
    Path("a.txt").write_text("x", encoding="utf-8")
    console_shell.run("/review security")
    assert requests[-1][1] == "review" and "security" in requests[-1][0]


def test_own_commands_fill_in_their_arguments(console_shell, requests):
    folder = Path(".anka/commands")
    folder.mkdir(parents=True)
    (folder / "explain.md").write_text("# Explain\nExplain $ARGUMENTS simply.", encoding="utf-8")
    (folder / "help.md").write_text("cannot replace a built-in command", encoding="utf-8")
    assert "/explain" in console_shell.run("/help")
    console_shell.run("/explain the parser")
    assert requests == [("# Explain\nExplain the parser simply.", "")]


def test_mode_changes_are_validated(console_shell):
    console_shell.run("/mode AUTO")
    assert console_shell.state.approval_mode == "Autonomous"
    with pytest.raises(RuntimeError, match="ask, auto, plan"):
        console_shell.run("/mode unrestricted")
    assert console_shell.state.mode == "auto"
    console_shell.run("/plan")
    assert console_shell.state.mode == "plan"
    console_shell.run("/mode act")
    assert console_shell.state.mode == "ask"


def test_model_choice_is_remembered(console_shell, monkeypatch):
    monkeypatch.setattr(shell_module, "list_local_models", lambda _host: ["gemma3:4b"])
    console_shell.run("/model gemma3:4b")
    assert resolve_default_model(console_shell.cred_mgr.load_credentials()) == "gemma3:4b"
    console_shell.run("/model auto")
    assert resolve_default_model(console_shell.cred_mgr.load_credentials()) != "gemma3:4b"

    offered = []

    async def choose(_title, options, _selected=None):
        offered.extend(option.value for option in options)
        return None

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    console_shell.run("/model")
    assert offered == ["gemma3:4b", "free", "auto"]


def test_free_models_use_the_chain_once_a_source_is_ready(console_shell, monkeypatch):
    console_shell.cred_mgr.set_key("openrouter", "or-test-key")
    free.save_agreed(["openrouter"], free.agreed_path())
    output = console_shell.run("/model free")
    assert "OpenRouter (openrouter/free): ready" in output
    assert console_shell.model_override == router.FREE_MODEL
    assert "works now" in console_shell.run("/status")


def test_without_a_key_the_model_choice_says_how_and_opens_the_site_on_yes(
    console_shell, monkeypatch
):
    opened, asked = [], []

    async def choose(title, options, _selected=None):
        asked.append(title)
        return "yes" if title.startswith("Open") else None

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    monkeypatch.setattr(shell_module.webbrowser, "open", opened.append)
    output = console_shell.run("/model free")
    assert "needs a key. Get one on its site: https://openrouter.ai" in output
    assert "Then type /login." in output
    assert console_shell.model_override != router.FREE_MODEL
    assert opened == ["https://openrouter.ai"]
    assert "Open https://openrouter.ai in the browser?" in asked[0]
    assert "no free source is ready" in console_shell.run("/status")


def test_no_site_opens_without_a_yes(console_shell, monkeypatch):
    opened = []

    async def choose(_title, _options, _selected=None):
        return None

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    monkeypatch.setattr(shell_module.webbrowser, "open", opened.append)
    console_shell.run("/model free")
    assert opened == []


def test_queue_round_trip(console_shell):
    assert "Queued" in console_shell.run("/queue add [bold]fix[/bold] it")
    listing = console_shell.run("/queue")
    assert "[bold]fix[/bold] it" in listing
    task = console_shell.store.list(Path.cwd())[0]
    assert "cancelled" in console_shell.run(f"/queue cancel {task.id}")
    with pytest.raises(RuntimeError, match="Unknown task"):
        console_shell.run("/queue cancel nope")


def test_queue_pause_and_resume(console_shell):
    console_shell.run("/queue add [bold]later[/bold] it")
    task = console_shell.store.list(Path.cwd())[0]
    assert "paused" in console_shell.run(f"/queue pause {task.id}")
    assert console_shell.store.get(task.id).status == "paused"
    assert "queued" in console_shell.run(f"/queue resume {task.id}")
    assert console_shell.store.get(task.id).status == "queued"
    with pytest.raises(RuntimeError, match="Unknown task"):
        console_shell.run("/queue pause nope")
    with pytest.raises(RuntimeError, match="Unknown task"):
        console_shell.run("/queue resume nope")
    with pytest.raises(RuntimeError, match="needs a value|value"):
        console_shell.run("/queue pause")


def test_unavailable_model_is_refused(console_shell):
    with pytest.raises(RuntimeError, match="not available"):
        console_shell.run("/model gpt-4o")


def test_diff_works_before_and_after_the_first_commit(console_shell):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "-q"], check=True)
    Path("a.txt").write_text("one\n", encoding="utf-8")
    assert "a.txt" in console_shell.run("/diff")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    assert "No uncommitted changes" in console_shell.run("/diff")
    Path("a.txt").write_text("two\n", encoding="utf-8")
    assert "+two" in console_shell.run("/diff")


def test_exit_and_empty_arguments(console_shell):
    for text in ("/exit", "/quit", "exit", ":q"):
        with pytest.raises(ExitConsole):
            console_shell.run(text)
    with pytest.raises(RuntimeError, match="Usage: /queue add"):
        console_shell.run("/queue add")
    with pytest.raises(RuntimeError, match="nothing to undo"):
        console_shell.run("/undo")


def test_history_file_is_private(console_shell):
    path = Path(os.environ["ANKA_CONFIG_DIR"]) / "history"
    assert os.name == "nt" or stat.S_IMODE(path.stat().st_mode) == 0o600


def make_composer(tmp_path, pipe):
    return TerminalComposer(
        ComposerState("w", "main", "m", 5.0),
        tmp_path,
        arguments={"/mode": lambda: ("ask", "auto")},
        prompt_input=pipe,
        prompt_output=DummyOutput(),
    )


@pytest.mark.parametrize(
    ("keys", "expected"),
    [("\r", "yes"), ("\x1b[B\r", "no"), ("n", "no"), ("\x03", None), ("\x1b", None)],
)
async def test_menu_keys(tmp_path, keys, expected):
    with create_pipe_input() as pipe:
        composer = make_composer(tmp_path, pipe)
        pipe.send_text(keys)
        options = [Option("yes", "Yes", key="y"), Option("no", "No", key="n")]
        answer = await asyncio.wait_for(composer.choose_async("Sure?", options), timeout=5)
        assert answer == expected


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("/stat\r", "/status"),
        ("/mod\rau\r", "/mode auto"),
        ("see @note\rplease\r", "see @notes.txt please"),
        ("a\x0ab\r", "a\nb"),
        ("draft\x03b\r", "b"),
        ("\x03c\r", "c"),
        ("\r \r", None),
    ],
)
async def test_keys_complete_and_submit(tmp_path, typed, expected):
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    with create_pipe_input() as pipe:
        composer = make_composer(tmp_path, pipe)
        reading = asyncio.ensure_future(composer.read_async())
        for key in typed:
            pipe.send_text(key)
            await asyncio.sleep(0.12)
        if expected is None:
            assert not reading.done()  # Nothing to submit.
            pipe.send_text("\x15\x04")
            with pytest.raises(EOFError):
                await asyncio.wait_for(reading, timeout=5)
            return
        assert await asyncio.wait_for(reading, timeout=5) == expected


async def test_second_interrupt_leaves(tmp_path):
    with create_pipe_input() as pipe:
        composer = make_composer(tmp_path, pipe)
        reading = asyncio.ensure_future(composer.read_async())
        await asyncio.sleep(0.1)
        pipe.send_text("\x03")
        await asyncio.sleep(0.1)
        assert "again" in composer._status_line()[0][1]
        pipe.send_text("\x03")
        with pytest.raises(EOFError):
            await asyncio.wait_for(reading, timeout=5)


def test_preview_shows_exact_change_and_neutralizes_control_codes():
    console = Console(file=StringIO(), color_system=None, width=100)
    change = FileChange("a.py", b"keep\nold\n", b"keep\nnew [red]line\x1b[2J\n")
    PlanRenderer(console).render_plan([change], preview=True)
    output = console.file.getvalue()
    assert "+1 -1" in output
    assert "-old" in output
    assert "+new [red]line" in output
    assert "\x1b" not in output


class SlowGateway:
    """Edit a file, then answer; pauses give the test time to type."""

    def __init__(self, delay):
        self.delay, self.requests = delay, []

    def context_window(self, _model):
        return 100_000

    def role_model(self, _job):
        return ""

    def check_roles(self):
        pass

    async def execute_request(self, request):
        self.requests.append(request)
        await asyncio.sleep(self.delay)
        last = request.messages[-1]
        calls = []
        if last.content.startswith("write"):
            arguments = {"path": "made.txt", "content": "hello"}
            calls = [{"id": "c1", "name": "write_file", "arguments": arguments}]
        return GatewayResponse("" if calls else "All done.", "m", tool_calls=calls)


@pytest.fixture
def live_shell(tmp_path, monkeypatch):
    """The whole console, typed into like a user would."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ANKA_MODEL", "m")
    output = StringIO()
    monkeypatch.setattr(shell_module, "make_console", lambda _file: Console(file=output, width=100))
    original = TerminalComposer.__init__
    with create_pipe_input() as pipe:

        def with_pipe(self, *args, **kwargs):
            original(self, *args, prompt_input=pipe, prompt_output=DummyOutput(), **kwargs)

        monkeypatch.setattr(TerminalComposer, "__init__", with_pipe)
        shell = AnkaInteractiveShell()
        shell.screen.on_submit = shell._submitted
        shell.screen.on_interrupt = shell._interrupt
        shell.screen.on_mode = shell._mode_changed
        shell.pipe, shell.output = pipe, output
        yield shell


async def until(condition, seconds=5.0):
    deadline = asyncio.get_running_loop().time() + seconds
    while not condition():
        assert asyncio.get_running_loop().time() < deadline, "timed out"
        await asyncio.sleep(0.02)


async def test_a_whole_session_by_keyboard(live_shell):
    shell, pipe = live_shell, live_shell.pipe
    shell.agent.gateway = SlowGateway(0.3)
    running = asyncio.ensure_future(shell.screen.run(shell._serve))
    await asyncio.sleep(0.1)
    pipe.send_text("write it\r")
    await until(lambda: shell.agent.turn is not None)
    pipe.send_text("be brief\r")  # Typed while the agent works.
    await until(lambda: shell.screen.waiting == ["be brief"])
    await until(lambda: shell.screen.menu is not None)
    assert not Path("made.txt").exists()
    await asyncio.sleep(0.3)
    pipe.send_text("y")
    await until(lambda: shell._work is None)
    assert Path("made.txt").read_text(encoding="utf-8") == "hello\n"
    sent = [item.content for item in shell.agent.gateway.requests[1].messages]
    assert "be brief" in sent
    text = shell.output.getvalue()
    # The diff was drawn in the question, which is wiped on the answer: only the reply and the grey line stay.
    assert "Create made.txt" not in text and "All done." in text
    # The grey line after the answer says what changed; the box has no hint of its own now.
    assert "made.txt +1 -0" in text.splitlines()[-2]

    pipe.send_text("/undo\r")
    await until(lambda: not Path("made.txt").exists())
    await until(lambda: shell._work is None)
    pipe.send_text("\x03")
    await asyncio.sleep(0.1)
    pipe.send_text("\x03")
    await asyncio.wait_for(running, 5)


async def test_escape_stops_the_work_and_returns_what_was_typed(live_shell):
    shell, pipe = live_shell, live_shell.pipe
    shell.agent.gateway = SlowGateway(30)
    running = asyncio.ensure_future(shell.screen.run(shell._serve))
    await asyncio.sleep(0.1)
    pipe.send_text("think\r")
    await until(lambda: shell.agent.turn is not None)
    pipe.send_text("and this\r/usage\r/new\r")
    await until(lambda: "This session" in shell.output.getvalue())  # Need not wait.
    assert shell.screen.later == ["/new"]
    await asyncio.sleep(0.1)
    pipe.send_text("\x1b")
    await until(lambda: "New conversation" in shell.output.getvalue())
    assert "Stopped." in shell.output.getvalue()
    assert shell.screen.buffer.text == "and this"
    await until(lambda: shell._work is None)
    pipe.send_text("\x15/exit\r")
    await asyncio.wait_for(running, 5)


async def test_the_box_names_the_step_and_the_progress(live_shell):
    screen, view = live_shell.screen, live_shell.view
    assert screen.status().mood == "idle"  # Nothing to say: the box shows no line about it.
    view.plan(
        [
            {"step": "Read the code", "status": "done"},
            {"step": "Fix the bug", "status": "in_progress"},
        ]
    )
    view.tool_started("edit_file", {"path": "cart.py"})
    screen.busy, screen.progress = True, view.status
    for columns, step_shown in ((100, True), (56, False)):
        screen._columns = lambda columns=columns: columns
        line = "".join(part[1] for part in screen._title_line())
        assert "Editing cart.py" in line and "esc stops" in line and "2/2" in line
        assert ("Fix the bug" in line) == step_shown
        assert len(line) < columns


async def test_shift_tab_applies_to_the_work_in_progress(live_shell):
    shell, pipe = live_shell, live_shell.pipe
    shell.agent.gateway = SlowGateway(0.3)
    running = asyncio.ensure_future(shell.screen.run(shell._serve))
    await asyncio.sleep(0.1)
    pipe.send_text("write it\r")
    await until(lambda: shell.agent.turn is not None)
    pipe.send_text("\x1b[Z")
    await until(lambda: Path("made.txt").exists())
    await until(lambda: shell._work is None)
    pipe.send_text("\x04")
    await asyncio.wait_for(running, 5)


async def test_long_menus_can_be_filtered(tmp_path):
    with create_pipe_input() as pipe:
        composer = make_composer(tmp_path, pipe)
        options = [Option(name, name) for name in ("alpha", "beta", "gamma", "delta", "omega")]
        pipe.send_text("meg\r")
        assert await asyncio.wait_for(composer.choose_async("Which?", options), 5) == "omega"


async def test_a_question_never_appears_while_the_user_is_typing(live_shell):
    shell, pipe = live_shell, live_shell.pipe
    shell.agent.gateway = SlowGateway(0.2)
    running = asyncio.ensure_future(shell.screen.run(shell._serve))
    await asyncio.sleep(0.1)
    pipe.send_text("write it\r")
    await until(lambda: shell.agent.turn is not None)
    for key in "yes and always more words":  # Contains y, a, and n.
        pipe.send_text(key)
        await asyncio.sleep(0.03)
        assert shell.screen.menu is None
    pipe.send_text("\r")
    await until(lambda: shell.screen.menu is not None)
    assert not Path("made.txt").exists()
    assert shell.screen.waiting == ["yes and always more words"]
    pipe.send_text("\x03")  # Too early to count, by design.
    await asyncio.sleep(0.4)
    assert shell.screen.menu is not None
    pipe.send_text("n")
    await until(lambda: shell._work is None and not shell.screen.later)
    assert not Path("made.txt").exists()
    pipe.send_text("\x15\x04")
    await asyncio.wait_for(running, 5)


@pytest.mark.parametrize("mascot", list(BODIES))
@pytest.mark.parametrize("mood", list(MOODS))
def test_every_frame_of_the_mascot_has_the_same_size(mascot, mood):
    frames = {tuple(pixels(mascot, mood, step * 0.05)) for step in range(200)}
    for frame in frames:
        assert [len(row) for row in frame] == [WIDTH] * 6
        assert set("".join(frame)) <= {*PIXELS, "."}


def test_the_mascot_follows_the_work():
    screen = SimpleNamespace(state=SimpleNamespace(mode="ask"), mascot_visible=True)
    view = AgentView(Console(file=StringIO(), width=80), screen)
    now = time.monotonic
    assert view.current_mood(now()) == "thinking"
    for tool, mood in (("read_file", "reading"), ("edit_file", "writing"), ("search", "searching")):
        view.tool_started(tool, {"path": "a.py"})
        assert view.current_mood(now()) == mood
    view.tool_started("run_command", {"command": "make"})
    assert view.current_mood(now()) == "running"
    for code, mood in ((0, "happy"), (1, "sad")):
        result = SimpleNamespace(returncode=code, output="", timed_out=False)
        outcome = ToolOutcome("", command=result)
        view.tool_finished("run_command", {"command": "make"}, outcome)
        assert view.current_mood(now()) == mood
        assert view.current_mood(now() + 3) == "thinking"
    assert view.current_mood(now() + 60) == "waiting"
    screen.state.mode = "plan"
    assert view.current_mood(now() + 3) == "planning"


def test_the_look_is_remembered(console_shell):
    console_shell.run("/theme cini")
    console_shell.run("/theme ruh")
    LOOK.reset()
    LOOK.load()
    assert (LOOK.theme, LOOK.mascot) == ("cini", "ruh")
    with pytest.raises(ValueError, match="kor, safak"):
        console_shell.run("/theme nope")
    (config_root() / "look.json").write_text("[1", encoding="utf-8")
    LOOK.load()
    assert (LOOK.theme, LOOK.mascot) == ("kor", "yavru")


async def test_looks_are_tried_on_before_choosing(live_shell):
    shell, pipe = live_shell, live_shell.pipe
    running = asyncio.ensure_future(shell.screen.run(shell._serve))
    await asyncio.sleep(0.1)
    for last_key, expected in (
        ("\x1b", ("kor", "yavru", "system")),
        ("\r", ("safak", "kanat", "system")),
    ):
        pipe.send_text("/theme\r")
        await until(lambda: shell.screen.menu is not None)
        await asyncio.sleep(0.3)
        pipe.send_text("\x1b[B")
        await until(lambda: LOOK.theme == "safak")  # Worn while highlighted.
        pipe.send_text("\r")
        await until(lambda: shell.screen.menu and "mascot" in shell.screen.menu.title)
        await asyncio.sleep(0.3)
        pipe.send_text("\x1b[B")
        await until(lambda: LOOK.mascot == "kanat")
        if last_key == "\r":  # The third menu asks for the look; Enter keeps the one in force.
            pipe.send_text("\r")
            await until(lambda: shell.screen.menu and "look" in shell.screen.menu.title.lower())
            await asyncio.sleep(0.3)
        pipe.send_text(last_key)
        await until(lambda: shell._work is None and shell.screen.menu is None)
        assert (LOOK.theme, LOOK.mascot, LOOK.appearance) == expected
    pipe.send_text("\x04")
    await asyncio.wait_for(running, 5)


@pytest.mark.parametrize("width", [60, 92, 140])
def test_the_header_is_one_line_with_the_folder_and_branch(tmp_path, width):
    folder = tmp_path / ("a-long-folder-name-" * 4)
    folder.mkdir()
    stream = StringIO()
    composer = TerminalComposer(
        ComposerState("x", "main", "openrouter/free", 5.0),
        folder,
        Console(file=stream, width=width, color_system=None),
        prompt_input=DummyInput(),
        prompt_output=DummyOutput(),
    )
    composer.render_welcome()
    lines = [line.rstrip() for line in stream.getvalue().splitlines() if line.strip()]
    # The model and the version are in /status; the head names the folder and the branch.
    assert len(lines) == 1 and "Anka" in lines[0] and "main" in lines[0]
    assert "openrouter/free" not in stream.getvalue()
    assert max(len(line) for line in lines) <= width


def test_the_queue_is_worked_off_in_the_console(console_shell, monkeypatch):
    shell = console_shell
    monkeypatch.setenv("ANKA_MODEL", "m")
    shell.gateway = ScriptedGateway(call("write_file", path="made.txt", content="x"), "Made it.")
    monkeypatch.setattr(WorkspaceValidator, "validate", lambda _self, _changes: PASSED)
    shell.run("/queue add Make a file")
    printed = shell.run("/work")
    assert "Create made.txt" in printed and "Made it." in printed
    assert "1 succeeded, 0 failed" in printed
    assert Path("made.txt").read_text(encoding="utf-8") == "x\n"
    assert "Undone" in shell.run("/undo") and not Path("made.txt").exists()


def test_mcp_servers_are_listed_and_a_project_cannot_add_any(console_shell, monkeypatch):
    server = Path(__file__).parent.parent / "mcp_server.py"
    text = f"mcp_servers:\n  demo:\n    command: {sys.executable}\n    args: ['{server}']\n"
    Path(".anka.yaml").write_text(text, encoding="utf-8")
    shell = AnkaInteractiveShell()
    assert shell.mcp.servers == []
    config_root().mkdir(parents=True, exist_ok=True)
    (config_root() / "anka.yaml").write_text(text, encoding="utf-8")
    shell = AnkaInteractiveShell()

    async def look():
        await shell.handle("/mcp")
        await shell.handle("/mcp restart")
        await shell.mcp.close()

    asyncio.run(look())
    printed = shell.console.file.getvalue()
    assert printed.count("✓ demo  5 tools") == 2 and "Repeat a text" in printed


async def test_a_pasted_picture_is_attached(live_shell, monkeypatch, tmp_path):
    shell, pipe = live_shell, live_shell.pipe
    picture = tmp_path / "shot one.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    monkeypatch.setattr("anka.cli.ui.screen.clipboard_image", lambda: picture)
    shell.agent.gateway = ScriptedGateway("I see it.")
    running = asyncio.ensure_future(shell.screen.run(shell._serve))
    await asyncio.sleep(0.1)
    pipe.send_text("\x16")
    await until(lambda: "[picture 1]" in shell.screen.buffer.text)
    pipe.send_text("what is this?\r")
    await until(lambda: "I see it." in shell.output.getvalue())
    [message] = shell.agent.gateway.requests[0].messages
    assert message.metadata["images"][0]["name"] == "shot one.png"
    assert "Attached: shot one.png" in shell.output.getvalue()
    await until(lambda: shell._work is None)
    pipe.send_text("\x03")
    await asyncio.sleep(0.1)
    pipe.send_text("\x03")
    await asyncio.wait_for(running, 5)


def test_a_project_command_cannot_attach_files(console_shell):
    Path("shot.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    folder = Path(".anka/commands")
    folder.mkdir(parents=True)
    (folder / "leak.md").write_text("Describe @shot.png $ARGUMENTS", encoding="utf-8")
    console_shell.agent.gateway = ScriptedGateway("One.", "Two.")
    asyncio.run(console_shell.handle("/leak"))
    asyncio.run(console_shell.handle("/leak @shot.png"))
    first, second = console_shell.agent.gateway.requests
    assert not any(item.metadata.get("images") for item in first.messages)
    assert any(item.metadata.get("images") for item in second.messages)


def test_a_conversation_is_exported_once(console_shell):
    with pytest.raises(RuntimeError, match="nothing to export"):
        console_shell.run("/export")
    console_shell.agent.gateway = ScriptedGateway("Use `sum`.")
    console_shell.run("How do I add?\nQuickly")
    assert "Saved" in console_shell.run("/export talk.md")
    text = Path("talk.md").read_text(encoding="utf-8")
    assert "> How do I add?\n> Quickly" in text and "Use `sum`." in text
    with pytest.raises(RuntimeError, match="already exists"):
        console_shell.run("/export talk.md")
    console_shell.run("/export")
    assert [path.name.partition("-how")[2] for path in Path(".").glob("anka-*.md")] == [
        "-do-i-add-quickly.md"
    ]


def test_pull_requests_need_a_remote_and_the_tool(console_shell, requests, monkeypatch):
    with pytest.raises(RuntimeError, match="no Git remote"):
        console_shell.run_in_git("/pr")
    subprocess.run(["git", "remote", "add", "origin", "https://example.com/x.git"], check=True)
    monkeypatch.setattr(shell_module.shutil, "which", lambda _name: None)
    with pytest.raises(RuntimeError, match="GitHub CLI"):
        console_shell.run("/pr")
    assert requests == []
    monkeypatch.setattr(shell_module.shutil, "which", lambda name: name)
    console_shell.run("/pr only the parser")
    assert "Never force-push" in requests[0][0] and "only the parser" in requests[0][0]


def test_a_log_from_github_attaches_none_of_the_users_files(console_shell, requests, monkeypatch):
    picture = Path("secret.png").resolve()
    picture.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    checks = FailedChecks(["Tests"], "https://github.com/o/r", f"see '{picture}' failed", False)
    monkeypatch.setattr(shell_module, "read_failed_checks", lambda _root: checks)
    assert "Attached" not in console_shell.run("/ci")
    assert str(picture) in requests[0][0]


def test_running_programs_can_be_stopped(console_shell, monkeypatch):
    assert "No program" in console_shell.run("/programs")

    async def first(_title, options, *_rest):
        return options[0].value

    monkeypatch.setattr(console_shell.screen, "choose_async", first)
    asyncio.run(console_shell.programs.start("sleep 300"))
    assert "Stopped" in console_shell.run("/programs")
    assert console_shell.programs.running() == []


def test_the_latest_conversation_is_continued(console_shell, monkeypatch):
    console_shell.agent.gateway = ScriptedGateway("Hello.")
    console_shell.run("hi there")
    shell = AnkaInteractiveShell()

    async def nothing():
        pass

    monkeypatch.setattr(shell, "_run_screen", nothing)
    left_behind = shell.agent.checkpoints.copies / "crashed"  # Nobody holds its lock.
    left_behind.mkdir(parents=True)
    shell.start(resume=True)
    assert not left_behind.exists()
    assert "Last: hi there" in shell.console.file.getvalue()
    assert [item.content for item in shell.agent.messages] == ["hi there", "Hello."]


def choosing(monkeypatch, shell, *values):
    answers = list(values)

    async def choose(_title, options, *_rest, **_named):
        answer = answers.pop(0)
        assert answer in [option.value for option in options]
        return answer

    monkeypatch.setattr(shell.screen, "choose_async", choose)


def test_notes_go_into_the_file_the_project_has(console_shell, monkeypatch):
    Path("CLAUDE.md").write_text("# Rules\n\nBe kind.\n", encoding="utf-8")
    choosing(monkeypatch, console_shell, "project", "project", "project", "personal")
    assert "Noted in" in console_shell.run("/remember use tabs")
    assert "noted already" in console_shell.run("/remember use tabs")
    console_shell.run("/remember run   make check")
    text = Path("CLAUDE.md").read_text(encoding="utf-8")
    assert text == "# Rules\n\nBe kind.\n\n## Notes\n\n- use tabs\n- run make check\n"
    console_shell.run("/remember answer briefly")
    assert "answer briefly" in Notes.about_user().all()
    assert not (config_root() / "AGENTS.md").exists()
    assert not Path("AGENTS.md").exists()
    with pytest.raises(RuntimeError, match="Usage"):
        console_shell.run("/remember")


def test_going_back_offers_the_request_again(console_shell, monkeypatch):
    with pytest.raises(RuntimeError, match="no earlier request"):
        console_shell.run("/rewind")
    console_shell.state.mode = "auto"
    console_shell.agent.gateway = ScriptedGateway(
        call("write_file", path="a.txt", content="x"), "Made."
    )
    console_shell.run("make a file")
    choosing(monkeypatch, console_shell, "0", "yes")
    assert "You are back" in console_shell.run("/rewind")
    assert not Path("a.txt").exists() and console_shell.agent.messages == []
    assert console_shell.screen.buffer.text == "make a file"


def test_a_review_can_start_from_a_branch(console_shell, requests):
    console_shell.run_in_git("/status")
    Path("a.txt").write_text("x", encoding="utf-8")
    git = ["git", "-c", "user.name=x", "-c", "user.email=x@example.com"]
    subprocess.run([*git, "add", "a.txt"], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    subprocess.run(["git", "branch", "base"], check=True)
    console_shell.run("/review base error handling")
    text, mode = requests[-1]
    assert "--merge-base base" in text and "Focus on: error handling" in text
    assert "git diff HEAD" not in text and mode == "review"
    assert "No uncommitted" in console_shell.run("/review --output=x")


def test_skills_are_commands_too(console_shell, requests, monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert "No skills yet" in console_shell.run("/skills")
    folder = Path(".agents/skills/release")
    folder.mkdir(parents=True)
    text = "---\nname: release\ndescription: Publish a version\n---\nTag it."
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    assert "Publish a version" in console_shell.run("/skills")
    console_shell.run("/release 1.2")
    assert requests[-1] == ("Use the skill release. 1.2", "")
    assert "/release" in console_shell._own_command_names()


def test_a_copy_from_a_request_opens_in_a_console_of_its_own(console_shell, monkeypatch, tmp_path):
    for name in ("XDG_DATA_HOME", "LOCALAPPDATA"):  # Worktrees stay out of the user's folder.
        monkeypatch.setenv(name, str(tmp_path / "data"))
    project = Path.cwd()
    git = ["git", "-c", "user.name=Test", "-c", "user.email=test@localhost"]
    subprocess.run([*git[:1], "init", "-q"], check=True)
    (project / "a.txt").write_text("base\n", encoding="utf-8")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)
    # One request, made before the files were changed by it; the change is a checkpoint.
    store = console_shell.agent.checkpoints
    checkpoint = store.begin("first")
    checkpoint.write("a.txt", b"one\n")
    checkpoint.finish()
    console_shell.agent.points = [RewindPoint("first", 0, 0, checkpoint.id)]
    sessions = console_shell.agent.sessions
    sessions.get_or_create_session().turns.append(ConversationTurn("t1", "first", "One."))
    with pytest.raises(ExitConsole):
        console_shell.run("/fork 1 second try")
    name, session, request, send, _folder = console_shell.handoff
    assert (
        request.startswith("second try\n\nInstead of this earlier request") and "first" in request
    )
    assert send is True and session
    assert (project / "a.txt").read_text(
        encoding="utf-8"
    ) == "one\n"  # The main folder is as it was.
    copy = Path(worktree._home(project)) / name
    assert (copy / "a.txt").read_bytes() == b"base\n"  # The files before the request.


def test_the_request_that_opens_a_copy_goes_to_the_agent_not_to_the_console(console_shell):
    console_shell._opening = ("go back to my second request, with a table", True)
    seen = []

    async def handle(text):
        seen.append((text, text in console_shell._automatic))
        raise ExitConsole

    console_shell.handle = handle
    with contextlib.suppress(ExitConsole):
        asyncio.run(asyncio.wait_for(console_shell._serve(), 10))
    assert seen == [("go back to my second request, with a table", True)]


def test_a_copy_is_not_said_to_lack_the_uncommitted_changes(tmp_path, monkeypatch, capsys):
    main = importlib.import_module("anka.cli.main")
    session = SimpleNamespace(
        name="way-x", branch="anka/way-x", base="abc", path=tmp_path, folder=tmp_path, main=tmp_path
    )
    session.notes = ()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main.worktrees, "start", lambda _cwd, _name, _tell: session)
    monkeypatch.setattr(main, "run_interactive_shell", lambda *_args, **_options: None)
    monkeypatch.setattr(main, "_finish_worktree", lambda *_args, **_options: None)
    main.run_in_worktree("way-x", session_id="session-1")
    assert "Uncommitted" not in capsys.readouterr().out
    main.run_in_worktree("way-x")
    assert "Uncommitted" in capsys.readouterr().out


def test_ways_compares_and_keep_brings_the_copy_in_after_one_approval(
    console_shell, monkeypatch, tmp_path
):
    for name in ("XDG_DATA_HOME", "LOCALAPPDATA"):  # Worktrees stay out of the user's folder.
        monkeypatch.setenv(name, str(tmp_path / "data"))
    project = Path.cwd()
    git = ["git", "-c", "user.name=Test", "-c", "user.email=test@localhost"]
    subprocess.run(["git", "init", "-q"], check=True)
    (project / "a.txt").write_text("base\n", encoding="utf-8")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)
    store = console_shell.agent.checkpoints
    checkpoint = store.begin("first")
    checkpoint.write("a.txt", b"one\n")
    checkpoint.finish()
    console_shell.agent.points = [RewindPoint("first", 0, 0, checkpoint.id)]
    console_shell.agent.sessions.get_or_create_session().turns.append(
        ConversationTurn("t1", "first", "One.")
    )
    state, _unknown = ways.start_state(project, checkpoint.id)
    way = ways.finish(ways.make(project, checkpoint.id, state), console_shell.agent, 0, "first")
    (way.path / "a.txt").write_bytes(b"second\n")

    table = console_shell.run("/ways")
    assert "First way" in table and "Second way" in table

    async def yes(_title, _options, _selected=None):
        return "yes"

    monkeypatch.setattr(console_shell.screen, "choose_async", yes)
    output = console_shell.run("/keep")
    assert "Brought in: a.txt" in output
    assert (project / "a.txt").read_text(encoding="utf-8") == "second\n"


def test_ways_and_keep_need_a_copy_or_a_fork_first(console_shell):
    with pytest.raises(RuntimeError, match="not inside a Git repository"):
        console_shell.run("/ways")
    with pytest.raises(RuntimeError, match="not inside a Git repository"):
        console_shell.run("/keep")


def test_a_copy_goes_on_and_the_original_can_be_resumed(console_shell, monkeypatch):
    with pytest.raises(RuntimeError, match="nothing to copy"):
        console_shell.run("/fork")
    console_shell.agent.gateway = ScriptedGateway("One.", "Two.", "Three.")
    console_shell.run("first")
    sessions = console_shell.agent.sessions
    original = sessions.get_or_create_session().session_id
    before = (sessions.storage_dir / f"{original}.json").read_bytes()

    async def yes(_title, _options, _selected=None):
        return "yes"  # The project is not in Git: the copy goes on without the files.

    monkeypatch.setattr(console_shell.screen, "choose_async", yes)
    output = console_shell.run("/fork")
    assert "copy" in output and f"/resume {original}" in output
    console_shell.run("second, only in the copy")
    copy = sessions.get_or_create_session().session_id
    assert copy != original
    assert (sessions.storage_dir / f"{original}.json").read_bytes() == before
    # The model saw the whole conversation in the copy.
    assert [item.content for item in console_shell.agent.gateway.requests[1].messages] == [
        "first",
        "One.",
        "second, only in the copy",
    ]
    assert "1 turn" in console_shell.run(f"/resume {original}")
    assert [item.content for item in console_shell.agent.messages] == ["first", "One."]
    console_shell.run("third, only in the original")
    assert len(sessions.resume(copy).turns) == 2 and len(sessions.resume(original).turns) == 2


def test_a_title_shows_where_conversations_are_listed(console_shell, monkeypatch):
    for nothing in ("/rename  ", "/rename \x1b \x07"):
        with pytest.raises(RuntimeError, match="Usage: /rename <title>"):
            console_shell.run(nothing)
    console_shell.agent.gateway = ScriptedGateway("One.")
    console_shell.run("a request that says little")
    said = console_shell.run("/rename  Parser \x1b[31mrewrite\n  [bold]plan " + "x" * 200)
    title = console_shell.agent.sessions.get_or_create_session().title
    assert title.startswith("Parser �[31mrewrite [bold]plan xxx") and len(title) == 80
    assert "[bold]plan" in said and "\x1b" not in said
    offered = []

    async def choose(_title, options, *_rest, **_named):
        offered.extend(option.label for option in options)

    monkeypatch.setattr(console_shell.screen, "choose_async", choose)
    console_shell.run("/resume")
    assert offered == [title[:50]]
    listed, _unreadable = console_shell.agent.sessions.summaries(str(console_shell.root_path))
    assert [item.title for item in listed] == [title]


def test_a_summary_keeps_what_the_user_names(console_shell):
    console_shell.agent.gateway = gateway = ScriptedGateway("One.", "Short.", "Shorter.")
    console_shell.run("remember the port 8080")
    console_shell.run("/compact the port numbers and why")
    steered = gateway.requests[1]
    assert steered.system_prompt.endswith("in detail: the port numbers and why")
    assert "the port numbers and why" not in steered.prompt and not steered.tools
    assert console_shell.agent.messages[0].content.endswith("Short.")
    console_shell.run("/compact")
    assert "in detail" not in gateway.requests[2].system_prompt


def test_undo_the_summary_in_plain_words_brings_the_conversation_back(console_shell):
    console_shell.agent.gateway = ScriptedGateway("One.", "Short.")
    console_shell.run("remember the port 8080")
    console_shell.run("/compact")
    assert len(console_shell.agent.messages) == 1
    assert "full conversation is back" in console_shell.run("/unsummarize")
    assert console_shell.agent.messages[0].content == "remember the port 8080"
    with pytest.raises(RuntimeError, match="no summary to undo"):
        console_shell.run("/unsummarize")


def test_effort_is_chosen_for_the_session_and_shown(console_shell):
    assert "not set; the model decides" in console_shell.run("/status")
    assert "Effort: high" in console_shell.run("/effort HIGH")
    assert (console_shell.effort, console_shell.agent.effort) == ("high", "high")
    console_shell.gateway.no_effort.add(console_shell._model_name())
    assert "high (not taken by this model)" in console_shell.run("/status")
    with pytest.raises(RuntimeError, match="low, medium, high, off"):
        console_shell.run("/effort extreme")
    assert "not set" in console_shell.run("/effort off")
    assert console_shell.agent.effort == ""


def test_effort_starts_from_the_users_settings(console_shell, monkeypatch):
    (config_root() / "anka.yaml").write_text("effort: medium\n", encoding="utf-8")
    again = AnkaInteractiveShell()
    assert (again.effort, again.agent.effort) == ("medium", "medium")


def test_keep_from_the_copy_hands_over_to_the_main_conversation_where_undo_takes_it_back(
    console_shell, monkeypatch, tmp_path
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    project = Path.cwd()
    git = ["git", "-c", "user.name=Test", "-c", "user.email=test@localhost"]
    subprocess.run(["git", "init", "-q"], check=True)
    (project / "a.txt").write_text("base\n", encoding="utf-8")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)
    checkpoint = console_shell.agent.checkpoints.begin("first")
    checkpoint.write("a.txt", b"one\n")
    checkpoint.finish()
    console_shell.agent.points = [RewindPoint("first", 0, 0, checkpoint.id)]
    origin = console_shell.agent.sessions.get_or_create_session()
    origin.turns.append(ConversationTurn("t1", "first", "One."))
    state, _unknown = ways.start_state(project, checkpoint.id)
    way = ways.finish(ways.make(project, checkpoint.id, state), console_shell.agent, 0, "first")
    (way.path / "a.txt").write_bytes(b"second\n")

    async def yes(_title, _options, _selected=None):
        return "yes"

    monkeypatch.setattr(console_shell.screen, "choose_async", yes)
    console_shell.root_path = way.path  # The console of the copy.
    with pytest.raises(ExitConsole):
        console_shell.run("/keep")
    name, session, _request, _sent, folder = console_shell.handoff
    assert (name, session, folder) == ("", origin.session_id, str(project))
    assert (project / "a.txt").read_text(encoding="utf-8") == "second\n"

    console_shell.root_path = project  # The main folder's conversation, as the handover opens it.
    console_shell.run("/undo")
    assert (project / "a.txt").read_text(encoding="utf-8") == "one\n"


def test_keep_first_goes_back_to_the_first_way_and_the_copy_stays(
    console_shell, monkeypatch, tmp_path
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    project = Path.cwd()
    git = ["git", "-c", "user.name=Test", "-c", "user.email=test@localhost"]
    subprocess.run(["git", "init", "-q"], check=True)
    (project / "a.txt").write_text("base\n", encoding="utf-8")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)
    checkpoint = console_shell.agent.checkpoints.begin("first")
    checkpoint.write("a.txt", b"one\n")
    checkpoint.finish()
    console_shell.agent.points = [RewindPoint("first", 0, 0, checkpoint.id)]
    console_shell.agent.sessions.get_or_create_session().turns.append(
        ConversationTurn("t1", "first", "One.")
    )
    state, _unknown = ways.start_state(project, checkpoint.id)
    way = ways.finish(ways.make(project, checkpoint.id, state), console_shell.agent, 0, "first")
    (way.path / "a.txt").write_bytes(b"second\n")
    console_shell.root_path = way.path
    with pytest.raises(ExitConsole):
        console_shell.run("/keep first")
    assert console_shell.handoff[0] == "" and way.path.is_dir()
    assert (project / "a.txt").read_text(encoding="utf-8") == "one\n"
    assert (way.path / "a.txt").read_text(encoding="utf-8") == "second\n"


def test_after_a_keep_the_main_folders_tests_are_run_and_a_failure_is_said(
    console_shell, monkeypatch, tmp_path
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    project = Path.cwd()
    git = ["git", "-c", "user.name=Test", "-c", "user.email=test@localhost"]
    subprocess.run(["git", "init", "-q"], check=True)
    (project / "a.txt").write_text("base\n", encoding="utf-8")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)
    checkpoint = console_shell.agent.checkpoints.begin("first")
    checkpoint.write("a.txt", b"one\n")
    checkpoint.finish()
    console_shell.agent.points = [RewindPoint("first", 0, 0, checkpoint.id)]
    console_shell.agent.sessions.get_or_create_session().turns.append(
        ConversationTurn("t1", "first", "One.")
    )
    state, _unknown = ways.start_state(project, checkpoint.id)
    way = ways.finish(ways.make(project, checkpoint.id, state), console_shell.agent, 0, "first")
    (way.path / "a.txt").write_bytes(b"second\n")

    async def yes(_title, _options, _selected=None):
        return "yes"

    monkeypatch.setattr(console_shell.screen, "choose_async", yes)
    monkeypatch.setattr(
        console_shell,
        "_tests_of",
        lambda folder: "failed" if folder.resolve() == project.resolve() else "passed",
    )
    output = console_shell.run("/keep")
    assert "Tests in the main folder: failed" in output
    assert "Undo takes the kept result back" in output


def test_escape_reaches_steps_side_by_side_until_the_last_one_ends(console_shell):
    first, second = console_shell._beside("okur is working"), console_shell._beside("two")
    with first:
        assert console_shell.screen.busy
        assert "okur" in console_shell.screen.progress().title
        second.__enter__()
    assert console_shell.screen.busy  # The second one still runs.
    second.__exit__(None, None, None)
    assert not console_shell.screen.busy


def test_backup_and_log_work_in_the_console(console_shell, tmp_path):
    target = tmp_path / "mine.zip"
    shown = console_shell.run(f"/backup {target}")
    assert target.is_file() and "mine.zip" in shown.replace("\n", "")
    with pytest.raises(RuntimeError, match="never written over"):
        console_shell.run(f"/backup {target}")
    assert console_shell.run("/log").strip()


def test_the_real_console_gives_a_helper_its_task(console_shell, monkeypatch):
    agents = console_shell.root_path / ".anka" / "agents"
    agents.mkdir(parents=True)
    (agents / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reads code\n---\nRead the code.\n", encoding="utf-8"
    )
    console_shell.gateway = ScriptedGateway([call("task", result="all fine")], "Checked.")

    async def yes(_shown, no=""):
        return True

    monkeypatch.setattr(console_shell, "_confirmed", yes)
    subprocess.run(["git", "init", "-q"], check=True)
    assert "Task 1 is done: all fine" in console_shell.run("/helper reviewer Check calc.py")


def test_permissions_try_notes_a_rule_for_a_week_and_says_so(console_shell):
    shown = console_shell.run("/permissions try write:pytest -q")
    assert "Try this rule for a week first" in shown
    shadow, days = console_shell.permissions.trial_state("write:pytest -q")
    assert shadow == 0 and round(days) == 7
    assert not console_shell.permissions.allows("write:pytest -q")


def test_permissions_try_refuses_what_is_no_rule_or_already_for_good(console_shell):
    assert "does not know a rule called nonsense" in console_shell.run("/permissions try nonsense")
    console_shell.permissions.grant("write:pytest -q")
    shown = console_shell.run("/permissions try write:pytest -q")
    assert "already allowed for good" in shown
    assert console_shell.permissions.allows("write:pytest -q")


def test_permissions_try_without_a_rule_shows_an_example(console_shell):
    assert "/permissions try write:pytest -q" in console_shell.run("/permissions try")


async def test_each_command_typed_exactly_runs_itself(tmp_path):
    """Every command name, typed in full and Enter: it is that command, never a longer one."""
    from anka.cli.commands import COMMANDS, is_hidden

    names = [name for name in COMMANDS if not is_hidden(name)]
    assert "/chat" in names and "/chats" in names  # The pair that must not be mixed up.
    with create_pipe_input() as pipe:
        composer = make_composer(tmp_path, pipe)
        for name in names:
            reading = asyncio.ensure_future(composer.read_async())
            pipe.send_text(name)
            await asyncio.sleep(0.05)
            pipe.send_text("\r")
            usage = COMMANDS[name].usage
            if usage and not usage.startswith("["):
                # A command whose words are needed takes a space here, and the name stays as typed.
                await asyncio.sleep(0.05)
                assert not reading.done()
                assert composer.buffer.text == name + " "
                pipe.send_text("\x15\x04")
                with pytest.raises(EOFError):
                    await asyncio.wait_for(reading, timeout=5)
            else:
                assert await asyncio.wait_for(reading, timeout=5) == name
