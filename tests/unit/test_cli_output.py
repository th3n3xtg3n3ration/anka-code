"""CLI output contract tests for the user-facing task flow."""

from io import StringIO
from types import SimpleNamespace

from rich.console import Console

from anka.cli.ui.approval import ApprovalManager
from anka.cli.ui.plan import PlanRenderer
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
        [{
            "path": "hello.py",
            "abs_path": str(hello_file),
            "size_str": "15 B",
        }]
    )

    output = stream.getvalue()
    assert "Next step" in output
    assert "python3 hello.py" in output


def test_blank_approval_is_not_accepted(monkeypatch):
    console, _stream = recording_console()
    manager = ApprovalManager(console)
    monkeypatch.setattr("builtins.input", lambda _prompt: "")

    assert manager.prompt_approval([SimpleNamespace(file_path="hello.py")]) is False
