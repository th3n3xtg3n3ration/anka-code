# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""CLI output contract tests for the user-facing task flow."""

import asyncio
import os
import subprocess
import sys
from io import StringIO

import pytest
from rich.console import Console

from anka.cli.ui.approval import ApprovalManager
from anka.cli.ui.plan import PlanRenderer
from anka.cli.ui.run import RunGuidanceRenderer
from anka.cli.ui.style import make_console
from anka.cli.ui.task_view import TaskView
from anka.execution.changes import FileChange


def recording_console():
    stream = StringIO()
    return Console(file=stream, color_system=None, force_terminal=False), stream


def test_plan_names_every_kind_of_change():
    console, stream = recording_console()
    PlanRenderer(console).render_plan(
        [
            FileChange("hello.py", None, b"x\n"),
            FileChange("main.py", b"a\n", b"b\n"),
            FileChange("old.py", b"a\n", None),
            FileChange("logo.png", None, b"\0"),
        ]
    )
    lines = stream.getvalue().split("\n")
    assert lines[:4] == [
        "● Create hello.py  +1",
        "● Edit main.py  +1 -1",
        "● Delete old.py  +0 -1",
        "● Create logo.png  binary file",
    ]


def test_run_guidance_names_a_new_program_only():
    console, stream = recording_console()
    RunGuidanceRenderer(console).render_guidance([FileChange("old.py", b"a", b"b")])
    assert stream.getvalue() == ""
    RunGuidanceRenderer(console).render_guidance([FileChange("hello.py", None, b"x")])
    assert "Next step" in stream.getvalue() and "python3 hello.py" in stream.getvalue()


@pytest.mark.asyncio
async def test_blank_approval_is_not_accepted():
    async def read_choice(_prompt):
        return ""

    console, _stream = recording_console()
    manager = ApprovalManager(console, input_reader=read_choice)

    assert await manager.prompt_approval([FileChange("hello.py", None, b"")]) is False


@pytest.mark.asyncio
async def test_approval_prompt_does_not_reuse_shell_prompt():
    prompts = []

    async def read_choice(prompt):
        prompts.append(prompt)
        return "n"

    console, stream = recording_console()
    manager = ApprovalManager(console, input_reader=read_choice)

    assert await manager.prompt_approval([FileChange("hello.py", None, b"")]) is False
    assert prompts == ["Choose [y/d/N]: "]
    assert "Anka >" not in stream.getvalue()


async def test_the_running_step_is_drawn_and_disappears():
    console = Console(file=StringIO(), color_system=None, width=90, force_terminal=True)
    view = TaskView(console)
    view.start_live()
    view.stream("start", "openrouter/free")
    view.plan([{"step": "Look around", "status": "in_progress"}])
    view.tool_started("run_command", {"command": "pytest -q"})
    await asyncio.sleep(0.2)
    view.end()
    drawn = console.file.getvalue()
    assert "Running pytest -q" in drawn and "Ctrl+C stops" in drawn and "0/1 Look around" in drawn
    assert "esc stops" not in drawn


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answers", "approved"),
    [(["apply"], True), (["review", "apply"], True), (["review", None], False), ([None], False)],
)
async def test_menu_approval_needs_an_explicit_yes(answers, approved):
    asked = []

    async def choose(title, options):
        asked.append([option.value for option in options])
        return answers.pop(0)

    console, _stream = recording_console()
    manager = ApprovalManager(console, chooser=choose)
    patch = FileChange("hello.py", None, b"print(1)\n")
    assert await manager.prompt_approval([patch]) is approved
    assert asked[0] == ["apply", "review", "cancel"]


def test_model_names_do_not_turn_into_pictures():
    out = StringIO()
    make_console(out).print("[dim]z-ai/glm-5.3:free: busy[/dim]")
    assert out.getvalue() == "z-ai/glm-5.3:free: busy\n"


@pytest.mark.parametrize("encoding", ["cp1252", "ascii", ""])
def test_a_sign_the_output_cannot_show_stops_nothing(encoding):
    """Windows gives output that goes to a file an old character set: `anka work > log.txt`."""
    code = (
        "from anka.cli.main import _write_any_text; _write_any_text(); print('\u25cf \u015f end')"
    )
    env = {key: value for key, value in os.environ.items() if key != "PYTHONIOENCODING"}
    if encoding:
        env["PYTHONIOENCODING"] = encoding
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr
    shown = done.stdout.decode("utf-8", "replace").strip()
    assert shown == ("? ? end" if encoding else "\u25cf \u015f end")
