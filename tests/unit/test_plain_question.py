# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""plain_text: a question is numbered lines, and no bar is drawn beside a diff or a question."""

from io import StringIO

from rich.console import Console

from anka.cli.ui.agent_view import AgentView
from anka.cli.ui.select import MenuView, Option


def rows(menu):
    return "".join(text for _style, text in menu._render()).splitlines()


OPTIONS = [Option("yes", "Yes, do it"), Option("no", "No, stop here")]


def test_a_numbered_question_reads_as_numbered_lines():
    menu = MenuView("Edit?", OPTIONS, lambda _v: None, columns=lambda: 80, numbered=True)
    text = rows(menu)
    assert any(row.strip().startswith("❯ 1. Yes, do it") for row in text)
    assert any(row.strip().startswith("2. No, stop here") for row in text)


def test_a_question_is_not_numbered_when_not_plain():
    menu = MenuView("Edit?", OPTIONS, lambda _v: None, columns=lambda: 80)
    assert not any("1." in row for row in rows(menu))


def test_plain_text_draws_no_bar_beside_lines():
    view = AgentView(Console(file=StringIO(), width=60, color_system=None), screen=None)
    assert "│" in view.bar()
    view.plain = True
    assert "│" not in view.bar() and view.bar().strip() == ""


def test_a_still_screen_redraws_on_a_step_change_only(monkeypatch, tmp_path):
    import asyncio
    from types import SimpleNamespace

    from anka.cli.ui import screen as screen_module

    monkeypatch.setattr(screen_module, "FRAME_SECONDS", 0.01)
    calls = []
    titles = iter(["Thinking"] * 5 + ["Running tests"] * 100)
    fake = SimpleNamespace(
        still=True,
        busy=True,
        menu=None,
        app=SimpleNamespace(invalidate=lambda: calls.append(1)),
        status=lambda: SimpleNamespace(title=next(titles)),
    )

    async def run():
        task = asyncio.ensure_future(screen_module.Screen._animate(fake))
        await asyncio.sleep(0.3)
        task.cancel()

    asyncio.run(run())
    assert 2 <= len(calls) <= 4  # One redraw per step, not one per frame.
