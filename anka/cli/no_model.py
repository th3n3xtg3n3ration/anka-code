# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What happens when no model is ready: two plain lines, and the ways on, picked with the arrows.

Nothing is sent to a company before the person picks a way on: the pick is the yes. After a way
that gives a working model, the sentence the person typed goes on by itself; otherwise it goes
back into the box, so it is not lost.
"""

from __future__ import annotations

import asyncio
from typing import Any, List, Optional

from rich.text import Text

from anka.agent import project_map
from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import Option
from anka.models.plain_errors import no_model_lines

FREE_PROVIDER = (
    "openrouter"  # Its free models are the first in the free table; see gateway/free.py.
)


def lines() -> List[str]:
    return no_model_lines()


def options() -> List[Option]:
    return [
        Option(
            "free",
            t("Free model: OpenRouter"),
            t("Your text goes to OpenRouter and its model partner. Free models only."),
        ),
        Option(
            "key",
            t("Enter a key"),
            t("You type it hidden. It is kept on this computer only."),
        ),
        Option(
            "local",
            t("Use a model on this computer"),
            t("Anka says how. It downloads nothing."),
        ),
        Option(
            "look",
            t("Look around without a model"),
            t("Anka shows the project's map. Your sentence stays in the box."),
        ),
    ]


LOCAL_HOW = (
    "Install Ollama from ollama.com and open it. In a terminal, run: ollama pull qwen3:4b. "
    "Then choose it with /model. Your sentence stays in the box until then."
)


async def ask(shell: Any, text: str) -> bool:
    """Offer the ways on; True when a model is ready now and ``text`` may go on."""
    for line in lines():
        shell.console.print(Text(line, LOOK.warn))
    choice: Optional[str] = None
    try:
        choice = await shell.screen.choose_async(t("How should Anka go on?"), options(), "free")
    except EOFError:
        pass  # Nobody can answer here, as with input from a file: the two lines are said.
    if choice in ("free", "key"):
        try:
            await shell._command_login(FREE_PROVIDER if choice == "free" else "")
        except RuntimeError as exc:
            shell.console.print(Text(str(exc), LOOK.bad))
        if shell._has_usable_model():
            return True
    elif choice == "local":
        shell.console.print(Text(t(LOCAL_HOW), LOOK.muted))
    elif choice == "look":
        drawn, hidden = await asyncio.to_thread(project_map.draw, shell.root_path)
        for line in drawn + ([t("[{count} more folders]", count=hidden)] if hidden else []):
            shell.console.print(line, markup=False, highlight=False)
    _keep_in_box(shell, text)
    return False


def _keep_in_box(shell: Any, text: str) -> None:
    if not shell.screen.buffer.text:
        shell.screen.buffer.insert_text(text)
