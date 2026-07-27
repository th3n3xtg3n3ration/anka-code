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
    assert "Proposed changes" in output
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
    assert prompts == ["Choose [y/N/e]: "]
    assert "Anka >" not in stream.getvalue()


def test_renderer_passes_one_input_reader_to_approval():
    async def reader(_prompt):
        return "n"

    console, _stream = recording_console()

    renderer = UXRenderer(console, input_reader=reader)

    assert renderer.approval.input_reader is reader


def test_activity_updates_one_transient_status(monkeypatch):
    instances = []

    class RecordingStatus:
        def __init__(self, message, **_kwargs):
            self.messages = [message]
            self.started = False
            self.stopped = False
            instances.append(self)

        def start(self):
            self.started = True

        def update(self, message):
            self.messages.append(message)

        def stop(self):
            self.stopped = True

    monkeypatch.setattr("anka.cli.ui.activity.Status", RecordingStatus)
    console, _stream = recording_console()
    activity = ActivityManager(console)

    activity.start("Analyzing request")
    activity.update("Planning changes")
    activity.update("Generating index.html (1/1)")
    activity.finish()

    assert len(instances) == 1
    assert instances[0].started is True
    assert instances[0].stopped is True
    assert len(instances[0].messages) == 3
