"""Console behavior, driven through its real command dispatch."""

import asyncio
import os
import stat
import subprocess
from io import StringIO
from pathlib import Path

import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from anka.cli import shell as shell_module
from anka.cli.commands import COMMAND_LIST, COMMANDS
from anka.cli.shell import AnkaInteractiveShell, ExitConsole
from anka.cli.ui.composer import ComposerState, TerminalComposer
from anka.cli.ui.plan import PlanRenderer
from anka.execution.autonomous import ProposedPatch


@pytest.fixture
def console_shell(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    # Rich output is recorded; prompt_toolkit stays away from the test terminal.
    monkeypatch.setattr(
        shell_module, "Console", lambda: Console(file=StringIO(), width=120, color_system=None)
    )
    original = TerminalComposer.__init__

    def without_terminal(self, *args, **kwargs):
        with create_pipe_input() as pipe:
            original(self, *args, prompt_input=pipe, prompt_output=DummyOutput(), **kwargs)

    monkeypatch.setattr(TerminalComposer, "__init__", without_terminal)
    shell = AnkaInteractiveShell()

    def run(text):
        shell.console.file.seek(0)
        shell.console.file.truncate()
        shell.handle(text)
        return shell.console.file.getvalue()

    shell.run = run
    return shell


def test_every_command_has_a_handler_and_help(console_shell):
    help_text = console_shell.run("/help")
    for command in COMMAND_LIST:
        assert callable(console_shell.handlers[command.name])
        assert command.name in help_text
    assert len(COMMANDS) == len(COMMAND_LIST)


@pytest.mark.parametrize(
    "command",
    ["/status", "/config", "/tools", "/doctor", "/models", "/queue", "/sessions", "/usage"],
)
def test_information_commands_work_in_an_empty_folder(console_shell, command):
    assert console_shell.run(command).strip()


def test_mistyped_command_never_reaches_a_model(console_shell, monkeypatch):
    def fail(_text):
        raise AssertionError("must not be sent to a model")

    monkeypatch.setattr(console_shell, "_run_chat", fail)
    monkeypatch.setattr(console_shell, "_run_task", fail)
    assert "Did you mean /status?" in console_shell.run("/statsu")
    assert "Unknown command" in console_shell.run("/xyzzy")


def test_requests_are_routed_and_overridable(console_shell, monkeypatch):
    routed = []
    monkeypatch.setattr(console_shell, "_run_chat", lambda text: routed.append(("chat", text)))
    monkeypatch.setattr(console_shell, "_run_task", lambda text: routed.append(("task", text)))
    for text in ("Python nedir?", "hatayı düzelt", "/ask hatayı düzelt", "/task Python nedir?"):
        console_shell.run(text)
    console_shell.run("/usr/local/bin eksik")
    assert [kind for kind, _text in routed] == ["chat", "task", "chat", "task", "chat"]


def test_mode_changes_are_validated(console_shell):
    console_shell.run("/mode AUTONOMOUS")
    assert console_shell.state.approval_mode == "Autonomous"
    with pytest.raises(RuntimeError, match="safe or autonomous"):
        console_shell.run("/mode unrestricted")
    assert console_shell.state.approval_mode == "Autonomous"


def test_queue_round_trip(console_shell):
    assert "Queued" in console_shell.run("/queue add [bold]fix[/bold] it")
    listing = console_shell.run("/queue")
    assert "[bold]fix[/bold] it" in listing
    task = console_shell.store.list(Path.cwd())[0]
    assert "cancelled" in console_shell.run(f"/queue cancel {task.id}")
    with pytest.raises(RuntimeError, match="Unknown task"):
        console_shell.run("/queue cancel nope")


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
    with pytest.raises(RuntimeError, match="Usage: /task"):
        console_shell.run("/task")
    with pytest.raises(RuntimeError, match="nothing to undo"):
        console_shell.run("/undo")


def test_history_file_is_private(console_shell):
    path = Path(os.environ["ANKA_CONFIG_DIR"]) / "history"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


async def test_nested_prompt_reads_inside_a_running_loop(tmp_path):
    with create_pipe_input() as pipe:
        composer = TerminalComposer(
            ComposerState("w", "main", "m", 5.0),
            tmp_path,
            prompt_input=pipe,
            prompt_output=DummyOutput(),
        )
        pipe.send_text("y\r")
        assert await asyncio.wait_for(composer.read_async("Choose: "), timeout=5) == "y"
        assert composer.session.multiline is True


def test_preview_shows_exact_change_and_neutralizes_control_codes():
    console = Console(file=StringIO(), color_system=None, width=100)
    patch = ProposedPatch(
        target_dir=Path("."),
        action_type="PATCH_FILE",
        file_path="a.py",
        content="keep\nnew [red]line\x1b[2J\n",
        description="",
        original="keep\nold\n",
    )
    PlanRenderer(console).render_plan([patch], preview=True)
    output = console.file.getvalue()
    assert "+1 -1" in output
    assert "-old" in output
    assert "+new [red]line" in output
    assert "\x1b" not in output


@pytest.mark.parametrize(
    ("typed", "expected"),
    [("/stat\t\r", "/status"), ("/mode au\t\r\r", "/mode autonomous"), ("a\x0ab\r", "a\nb")],
)
async def test_keys_complete_and_submit(tmp_path, typed, expected):
    with create_pipe_input() as pipe:
        composer = TerminalComposer(
            ComposerState("w", "main", "m", 5.0),
            tmp_path,
            arguments={"/mode": lambda: ("safe", "autonomous")},
            prompt_input=pipe,
            prompt_output=DummyOutput(),
        )
        assert composer.session.enable_history_search is False
        reading = asyncio.ensure_future(composer.session.prompt_async())
        for key in typed:
            pipe.send_text(key)
            await asyncio.sleep(0.15)
        assert await asyncio.wait_for(reading, timeout=5) == expected
        assert composer.state.interaction_mode.value == "Act"
