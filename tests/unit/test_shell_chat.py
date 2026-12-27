# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The console's chat methods on a real shell object: connect, listen, stop, the chat screen.

The token is typed out of sight (getpass is stood in for) and must reach no file of the config
folder, nor the console's output. Pairing with Slack needs its live socket, so it is a stand-in
here. The listening program is a stand-in child that prints one line and waits; the real
`anka chat run` cannot reach a stand-in, because the chat apps' addresses are fixed on purpose.
"""

import asyncio
import getpass
import sys
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.agent.programs import Programs
from anka.cli import chat_cmd
from anka.cli.shell import AnkaInteractiveShell

PROBE = "PROBESECRET7741"
GOOD_APP = f"xapp-1-{PROBE}-abcdef"
GOOD_BOT = f"xoxb-2-{PROBE}-abcdef"
STAND_IN = (
    # Git's bash on Windows reads a backslash as a sign of its own.
    f"{Path(sys.executable).as_posix()} -c \"import time; print('one message taken', flush=True); time.sleep(60)\""
)


class Screen:
    def __init__(self, answers):
        self.answers = list(answers)
        self.questions = []

    async def with_terminal(self, work):
        return work()

    async def choose_async(self, question, options, default):
        self.questions.append(question)
        return self.answers.pop(0) if self.answers else ""


class Store:
    """CredentialManager's stand-in: kept in memory, as a keyring would be."""

    saved = {}

    def get_key(self, name):
        return self.saved.get(name)

    def set_key(self, name, value):
        self.saved[name] = value


@pytest.fixture
def config(tmp_path, monkeypatch):
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    Store.saved = {}
    monkeypatch.setattr(chat_cmd, "CredentialManager", Store)
    return folder


def make_shell(root, answers=(), confirmed=True):
    shell = object.__new__(AnkaInteractiveShell)
    shell.console = Console(file=StringIO(), color_system=None, width=200)
    shell.root_path = root
    shell.programs = Programs(root)
    shell.programs.notice = lambda *args, **kwargs: None
    shell.cfg = SimpleNamespace(quiet_hours="")
    shell.screen = Screen(answers)
    shell.asked = []

    async def _confirmed(question, no=""):
        shell.asked.append(question)
        return confirmed

    shell._confirmed = _confirmed
    return shell


def output(shell):
    return shell.console.file.getvalue()


def files_with(folder, text):
    return [
        str(path.relative_to(folder))
        for path in folder.rglob("*")
        if path.is_file() and text.encode() in path.read_bytes()
    ]


def test_connect_slack_types_tokens_out_of_sight_and_keeps_no_probe_in_files(
    config, tmp_path, monkeypatch
):
    typed = iter([GOOD_APP, GOOD_BOT])
    prompts = []

    def hidden(prompt=""):
        prompts.append(prompt)
        return next(typed)

    monkeypatch.setattr(getpass, "getpass", hidden)
    monkeypatch.setattr(chat_cmd, "setup_app", lambda *args, **kwargs: 0)  # Pairing stand-in.
    shell = make_shell(tmp_path, answers=["n"])

    asyncio.run(shell._chat_connect("slack"))

    assert len(prompts) == 2  # Both tokens asked hidden, one after the other.
    assert PROBE not in output(shell)
    assert files_with(config, PROBE) == []  # Nor in history, session, audit or logs of the folder.
    assert Store.saved  # The keys went to the store, as the setup intends.


def test_a_failed_token_is_refused_and_nothing_of_it_is_written(config, tmp_path, monkeypatch):
    bad = f"xapp-{PROBE}!"  # Not a Slack token: the shape check refuses it.
    typed = iter([bad, GOOD_BOT])
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(typed))
    shell = make_shell(tmp_path, answers=["n"])

    asyncio.run(shell._chat_connect("slack"))

    assert "These are not the tokens" in output(shell)
    assert Store.saved == {}
    assert PROBE not in output(shell)
    assert files_with(config, PROBE) == []


def test_keep_listening_starts_a_program_and_stop_listening_ends_it(config, tmp_path, monkeypatch):
    monkeypatch.setattr(AnkaInteractiveShell, "_anka_program", lambda self, arguments: STAND_IN)
    monkeypatch.setattr(chat_cmd, "listen_arguments", lambda: [["chat", "run"]])
    shell = make_shell(tmp_path, answers=["yes"])

    async def scenario():
        await shell._chat_listen()
        program = shell.programs.running()[0]
        for _ in range(100):  # The stand-in prints its line when it starts.
            if "one message taken" in program.printed():
                break
            await asyncio.sleep(0.05)
        assert program.running
        assert "one message taken" in program.printed()
        await shell._chat_stop()
        return program

    program = asyncio.run(scenario())

    assert not program.running
    assert shell.programs.running() == []
    assert "Stopped listening: 1" in output(shell)
    shell.programs.close()


def test_closing_the_console_ends_listening_and_says_so(config, tmp_path, monkeypatch):
    monkeypatch.setattr(AnkaInteractiveShell, "_anka_program", lambda self, arguments: STAND_IN)
    monkeypatch.setattr(chat_cmd, "listen_arguments", lambda: [["chat", "run"]])
    shell = make_shell(tmp_path)

    async def scenario():
        await shell._chat_listen()
        return shell.programs.running()[0]

    program = asyncio.run(scenario())
    assert "Listening ends when you close Anka" in output(shell)
    shell.programs.close()  # What the console does when it closes.
    assert not program.running


def test_stop_listening_with_nothing_running_says_so(config, tmp_path):
    shell = make_shell(tmp_path)
    asyncio.run(shell._chat_stop())
    assert "Nothing was listening." in output(shell)


def test_the_chat_screen_is_at_most_eight_lines(config, tmp_path, monkeypatch):
    monkeypatch.setattr(chat_cmd, "connected", lambda app: app in ("slack", "telegram"))
    shell = make_shell(tmp_path)
    asyncio.run(shell._chat_screen())
    lines = [line for line in output(shell).splitlines() if line.strip()]
    assert 0 < len(lines) <= 8
    assert any(line.startswith("Slack: connected") for line in lines)
    assert any(line.startswith("Discord: not connected") for line in lines)


def test_a_program_line_fits_the_shell_that_runs_it(monkeypatch):
    from anka.execution import process

    line = ["C:\\Program Files\\py.exe", "-c", "run('x')"]
    monkeypatch.setattr(process, "WINDOWS", True)
    monkeypatch.setattr(process, "git_bash", lambda: None)
    assert process.shell_join(line) == "& 'C:\\Program Files\\py.exe' '-c' 'run(''x'')'"
    monkeypatch.setattr(process, "git_bash", lambda: "bash.exe")
    assert process.shell_join(line).startswith("'C:\\Program Files\\py.exe' -c ")
