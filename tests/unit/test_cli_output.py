"""CLI output contract tests for the user-facing task flow."""

from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.cli.ui.activity import ActivityManager
from anka.cli.ui.approval import ApprovalManager
from anka.cli.ui.plan import PlanRenderer
from anka.cli.ui.renderer import UXRenderer
from anka.cli.ui.run import RunGuidanceRenderer


def recording_console():
    stream = StringIO()
    return Console(file=stream, color_system=None, force_terminal=False), stream


def test_plan_uses_product_language_without_fake_test_step():
    console, stream = recording_console()
    renderer = PlanRenderer(console)
    renderer.render_plan(
        [
            SimpleNamespace(action_type="CREATE_FILE", file_path="hello.py"),
            SimpleNamespace(action_type="PATCH_FILE", file_path="anka/cli/main.py"),
        ]
    )

    output = stream.getvalue()
    assert "Create hello.py" in output
    assert "Update anka/cli/main.py" in output
    assert "Run tests" not in output


def test_run_guidance_handles_single_python_file(tmp_path):
    hello_file = tmp_path / "hello.py"
    hello_file.write_text("print('hello')\n", encoding="utf-8")
    console, stream = recording_console()
    renderer = RunGuidanceRenderer(console)

    renderer.render_guidance(
        [
            {
                "path": "hello.py",
                "abs_path": str(hello_file),
                "size_str": "15 B",
            }
        ]
    )

    output = stream.getvalue()
    assert "Next step" in output
    assert "python3 hello.py" in output


@pytest.mark.asyncio
async def test_blank_approval_is_not_accepted():
    async def read_choice(_prompt):
        return ""

    console, _stream = recording_console()
    manager = ApprovalManager(console, input_reader=read_choice)

    assert await manager.prompt_approval([SimpleNamespace(file_path="hello.py")]) is False


@pytest.mark.asyncio
async def test_approval_prompt_does_not_reuse_shell_prompt():
    prompts = []

    async def read_choice(prompt):
        prompts.append(prompt)
        return "n"

    console, stream = recording_console()
    manager = ApprovalManager(console, input_reader=read_choice)

    assert await manager.prompt_approval([SimpleNamespace(file_path="hello.py")]) is False
    assert prompts == ["Choose [y/d/N]: "]
    assert "Anka >" not in stream.getvalue()


def test_renderer_passes_one_input_reader_to_approval():
    async def reader(_prompt):
        return "n"

    console, _stream = recording_console()

    renderer = UXRenderer(console, input_reader=reader)

    assert renderer.approval.input_reader is reader


def test_activity_shows_steps_output_and_model_changes():
    console = Console(file=StringIO(), color_system=None, width=90)
    activity = ActivityManager(console)

    def drawn():
        with console.capture() as capture:
            console.print(activity.render())
        return capture.get()

    activity.start("Planning")
    activity.stream("start", "openrouter/free")
    activity.stream("reasoning", "The user wants\na script")
    assert "The user wants a script" in drawn()
    activity.stream("text", '{"files": []}')
    assert "files" not in drawn()  # A plan is not something to read.

    activity.update("Writing hello.py")
    activity.stream("start", "openrouter/free")
    activity.stream("start", "gemma3:4b")
    activity.stream("text", "import os\nprint('hi')\x1b[2J")
    view = drawn()
    assert "✓ Planning" in view
    assert "openrouter/free did not answer, switched to gemma3:4b" in view
    assert "print('hi')" in view
    assert "2 lines" in view
    assert "\x1b" not in view

    activity.last_output -= 30
    assert "quiet for 30s" in drawn()
    activity.finish()
    assert console.file.getvalue() == ""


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
    patch = SimpleNamespace(file_path="hello.py", original="", content="print(1)\n")
    assert await manager.prompt_approval([patch]) is approved
    assert asked[0] == ["apply", "review", "cancel"]
