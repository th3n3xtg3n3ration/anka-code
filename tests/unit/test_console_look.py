# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The plainer console: one-line head and work line, folded steps, inline choices, and looks."""

from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from prompt_toolkit.input import DummyInput
from prompt_toolkit.output import DummyOutput
from rich.cells import cell_len
from rich.console import Console

from anka.agent.tools import Approval, ToolOutcome
from anka.cli import look_setting
from anka.cli.settings import SettingsError
from anka.cli.ui import palette
from anka.cli.ui.agent_view import AgentView
from anka.cli.ui.composer import ComposerState, TerminalComposer
from anka.cli.ui.palette import LOOK, PALETTES
from anka.cli.ui.select import MenuView, Option
from anka.execution.changes import FileChange


@pytest.fixture(autouse=True)
def fresh_look(monkeypatch):
    monkeypatch.delenv("COLORFGBG", raising=False)
    yield
    LOOK.reset()


def _contrast(first: str, second: str) -> float:
    high, low = sorted((palette.luminance(first), palette.luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


WHITE, BLACK = "#ffffff", "#000000"


@pytest.mark.parametrize("theme", sorted(PALETTES))
def test_the_light_look_reads_on_white(theme):
    LOOK.choose(theme)
    LOOK.choose("light")
    for name in ("accent", "good", "bad", "warn", "muted"):
        assert _contrast(getattr(LOOK, name), WHITE) >= 4.5, name
    assert _contrast(LOOK.faint, WHITE) >= 3
    text, background = LOOK.band.split(" on ")
    assert _contrast(text, background) >= 4.5


@pytest.mark.parametrize("theme", sorted(PALETTES))
def test_the_system_look_reads_on_white_and_on_black_when_the_background_is_unknown(theme):
    LOOK.choose(theme)
    LOOK.choose("system")
    assert LOOK.look_variant == "neutral"
    for name in ("accent", "good", "bad", "warn", "muted", "faint"):
        for background in (WHITE, BLACK):
            assert _contrast(getattr(LOOK, name), background) >= 3, (name, background)
    text, background = LOOK.band.split(" on ")
    assert _contrast(text, background) >= 4.5


def test_the_dark_look_is_the_palette_as_it_was():
    LOOK.choose("kor")
    LOOK.choose("dark")
    assert LOOK.accent == PALETTES["kor"].accent
    assert LOOK.muted == PALETTES["kor"].muted


def test_system_follows_the_terminal_background_only_when_it_says_so(monkeypatch):
    monkeypatch.setenv("COLORFGBG", "15;0")
    assert palette.background() == "dark" and palette.variant_of("system") == "dark"
    monkeypatch.setenv("COLORFGBG", "0;15")
    assert palette.background() == "light" and palette.variant_of("system") == "light"
    monkeypatch.setenv("COLORFGBG", "garbage")
    assert palette.background() == "" and palette.variant_of("system") == "neutral"
    assert palette.variant_of("light") == "light"


def test_the_look_setting_falls_back_to_system(tmp_path):
    path = tmp_path / "anka.yaml"
    assert look_setting.read(path) == "system"
    path.write_text("appearance: light\n", encoding="utf-8")
    assert look_setting.read(path) == "light"
    path.write_text("appearance: purple\n", encoding="utf-8")
    assert look_setting.read(path) == "system"
    path.write_text("[not, settings", encoding="utf-8")
    assert look_setting.read(path) == "system"


def test_the_look_is_saved_beside_the_other_settings(tmp_path):
    path = tmp_path / "anka.yaml"
    path.write_text("# mine\nbudget:\n  max_usd_per_task: 5\n", encoding="utf-8")
    look_setting.save(path, "dark")
    text = path.read_text(encoding="utf-8")
    assert "# mine" in text and "max_usd_per_task: 5" in text
    assert look_setting.read(path) == "dark"
    look_setting.save(path, "light")
    assert path.read_text(encoding="utf-8").count("appearance") == 1


def test_a_file_that_cannot_be_changed_safely_stays_as_it_is(tmp_path):
    path = tmp_path / "anka.yaml"
    path.write_text("# mine\nbudget: [\n", encoding="utf-8")
    with pytest.raises(SettingsError):
        look_setting.save(path, "dark")
    assert path.read_text(encoding="utf-8") == "# mine\nbudget: [\n"


def _composer(width: int, folder: Path, branch: str = "main") -> TerminalComposer:
    stream = StringIO()
    composer = TerminalComposer(
        ComposerState("x", branch, "openrouter/free", 5.0),
        folder,
        Console(file=stream, width=width, color_system=None),
        prompt_input=DummyInput(),
        prompt_output=DummyOutput(),
    )
    composer.stream = stream  # type: ignore[attr-defined]
    return composer


def test_the_head_is_one_line_and_the_hints_are_for_a_first_conversation(tmp_path):
    folder = tmp_path / "shop"
    folder.mkdir()
    plain = _composer(100, folder)
    plain.render_welcome("", hints=False)
    shown = [line for line in plain.stream.getvalue().splitlines() if line.strip()]
    assert shown == ["Anka  shop · main"]

    first = _composer(100, folder)
    first.render_welcome("", hints=True)
    # The head, then the plain-words line and the list of keys.
    assert len([line for line in first.stream.getvalue().splitlines() if line.strip()]) == 3


def test_the_quiet_line_shows_mode_left_and_model_right_unless_the_user_set_one():
    def line(mode: str, fields=None, columns=100):
        box = SimpleNamespace(
            _exit_armed_until=0,
            vim=False,
            in_private=False,
            state=ComposerState("shop", "main", "anka/a-model-5-6", 5.0, approval_mode="Safe"),
            _columns=lambda: columns,
            _room=lambda: columns - 4,
            status=lambda: SimpleNamespace(hint=""),
            status_fields=fields,
        )
        box.state.mode = mode
        for name in ("_line_parts",):
            setattr(box, name, getattr(TerminalComposer, name).__get__(box))
        box.status_fields = fields
        return "".join(text for _style, text in TerminalComposer._status_line(box))

    shown = line("ask")
    assert "Ask permission" in shown and "⇧Tab" in shown and shown.endswith("a-model-5-6")
    assert "Plan mode" in line("plan")
    assert "a-model" in line("ask", ["model"])  # The user's own line replaces the quiet one.
    narrow = line("auto", columns=50)
    assert narrow.index("a-model-5-6") < narrow.index("Accept edits automatically")


def test_choices_sit_on_one_line_when_they_fit_and_stack_when_they_do_not():
    options = [
        Option("yes", "Yes", key="y"),
        Option("no", "No, stop here", key="n"),
    ]
    wide = MenuView("Edit?", options, lambda _v: None, columns=lambda: 120, inline=True)
    rows = "".join(text for _style, text in wide._render()).splitlines()
    assert any("Yes" in row and "No, stop here" in row for row in rows)
    narrow = MenuView("Edit?", options, lambda _v: None, columns=lambda: 20, inline=True)
    rows = "".join(text for _style, text in narrow._render()).splitlines()
    assert any(row.strip().startswith("❯ Yes") for row in rows)
    assert not any("Yes" in row and "No" in row for row in rows)
    plain = MenuView("Edit?", options, lambda _v: None, columns=lambda: 120)
    rows = "".join(text for _style, text in plain._render()).splitlines()
    assert not any("Yes" in row and "No" in row for row in rows)


def _console() -> tuple[AgentView, StringIO]:
    stream = StringIO()
    console = Console(file=stream, width=100, color_system=None)
    screen = SimpleNamespace(state=ComposerState("shop", "main", "m", 5.0), rows=lambda: 40)
    return AgentView(console, screen), stream


def test_an_edit_allowed_beforehand_shows_only_the_grey_line_after_the_answer():
    view, stream = _console()
    change = FileChange("shop/cart.py", before=b"a\n", after=b"b\nc\n")
    view.begin()
    view.tool_started("edit_file", {"path": "shop/cart.py"})
    view.tool_finished("edit_file", {"path": "shop/cart.py"}, ToolOutcome("ok", change=change))
    view.end()
    shown = stream.getvalue()
    assert shown.splitlines()[-1].startswith("shop/cart.py +2 -1")
    assert "+b" not in shown and "-a" not in shown  # The diff is behind Ctrl+O.


def test_a_failed_read_is_still_shown_and_a_good_step_is_folded():
    view, stream = _console()
    view.begin()
    view.tool_started("read_file", {"path": "gone.py"})
    view.tool_finished(
        "read_file", {"path": "gone.py"}, ToolOutcome("Error: no such file", failed=True)
    )
    view.tool_started("read_file", {"path": "ok.py"})
    view.tool_finished("read_file", {"path": "ok.py"}, ToolOutcome("print(1)"))
    view.end()
    shown = stream.getvalue()
    assert "Could not read gone.py" in shown
    assert "ok.py" not in shown


def test_the_work_line_is_one_line_that_says_what_anka_does_now():
    view, _stream = _console()
    view.begin()
    view.tool_started("read_file", {"path": "shop/cart.py"})
    stream = StringIO()
    Console(file=stream, width=80, color_system=None).print(view.render())
    lines = [line for line in stream.getvalue().splitlines() if line.strip()]
    assert len(lines) == 1 and lines[0].startswith("● ")
    assert cell_len(lines[0]) <= 80


@pytest.mark.parametrize(
    "kind, title, detail, seen",
    [
        ("mcp", "shop · refund", '{\n  "amount": 900\n}', ["shop · refund", "900", "sandbox"]),
        ("search", "python dates", "python dates", ["python dates"]),
        ("program", "npm run dev", "npm run dev", ["npm run dev", "Outside the sandbox"]),
        ("command", "pip install x", "pip install x\nWith network", ["pip install x", "network"]),
        ("fetch", "https://a.test/b", "https://a.test/b", ["https://a.test/b"]),
    ],
)
async def test_a_question_shows_all_that_is_agreed_to(monkeypatch, kind, title, detail, seen):
    """What a tool is given is part of the question: a yes covers it."""
    view, _stream = _console()
    asked = []

    async def question(sentence, options, kind, about, preamble=""):
        asked.append(sentence + preamble)
        return "no"

    monkeypatch.setattr(view, "_question", question)
    await view.approve(Approval(kind, title, detail))
    for part in seen:
        assert part in asked[0], (part, asked[0])


def _under_the_box(composer, monkeypatch, width: int) -> str:
    monkeypatch.setattr(composer, "_columns", lambda: width)
    monkeypatch.setattr(composer, "_room", lambda: width - 4)
    return "".join(part[1] for part in composer._status_line())


@pytest.mark.parametrize("width", [100, 48])
def test_the_line_under_the_box_tells_what_matters_only_when_it_does(tmp_path, monkeypatch, width):
    composer = _composer(width, tmp_path)
    quiet = _under_the_box(composer, monkeypatch, width)
    assert "context" not in quiet and "queued" not in quiet
    composer.state.context = 0.49
    assert _under_the_box(composer, monkeypatch, width) == quiet
    composer.state.context, composer.state.queued = 0.62, 2
    full = _under_the_box(composer, monkeypatch, width)
    assert "62% context" in full and "2 queued" in full and "⇧Tab" in full
    composer.in_private = True
    assert "private" in _under_the_box(composer, monkeypatch, width)
