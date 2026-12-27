# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The console side of a draft goal: each question in turn, the whole draft shown, one yes."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

from rich.console import Console
from rich.text import Text

from anka.agent import draft, images, quick_spec, specs
from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import Option
from anka.cli.ui.style import printable
from anka.gateway import GatewayRequest
from anka.protocols.messages import AnkaMessage, MessageRole
from anka.workspace import resolve_workspace_path

Ask = Callable[[str, str], Awaitable[Any]]


def _show(console: Console, text: str) -> None:
    for line in text.splitlines():
        console.print(Text(printable(line), LOOK.muted), highlight=False)


async def _questions(screen: Any, console: Console, value: draft.Draft) -> None:
    """One question at a time; the default is taken unless the user types another answer."""
    for number, question in enumerate(value.questions, 1):
        title = t(
            "Question {number} of {total}: {text}",
            number=number,
            total=len(value.questions),
            text=printable(question.text),
        )
        choice = await screen.choose_async(
            title,
            [
                Option(
                    "default",
                    t("Take the default: {value}", value=printable(question.default)),
                    key="y",
                ),
                Option("change", t("Type another answer"), key="n"),
            ],
            selected="default",
        )
        if choice == "change":
            typed = " ".join((await screen.ask_reason(t("Type the answer, then Enter."))).split())
            if typed:
                question.answer = printable(typed[: draft.MAX_TEXT])


# A file name in a sentence: the design, when it is a file of the project.
DESIGN_WORDS = re.compile(
    r"(?<![\w/.-])([\w./-]+\.(?:md|txt|mmd|mermaid|puml|plantuml|dot|svg|png|jpe?g|gif|webp))(?![\w.])",
    re.IGNORECASE,
)


def split_design(root: Path, sentence: str) -> Tuple[str, str]:
    """The design file named in a sentence ("--design FILE" or a file name), and the rest of it."""
    if sentence.startswith("--design "):
        where, _, rest = sentence[len("--design ") :].partition(" ")
        return where, rest.strip()
    for found in DESIGN_WORDS.finditer(sentence):
        try:  # A name that leads out of the project is not a design: it stays words.
            path = resolve_workspace_path(root, found.group(1))
        except (RuntimeError, ValueError, OSError):
            continue
        if path.is_file():
            rest = sentence[: found.start()] + sentence[found.end() :]
            return found.group(1), " ".join(rest.split())
    return "", sentence.strip()


def design_input(
    root: Path, where: str, can_see_pictures: bool
) -> Tuple[str, Optional[Dict[str, str]]]:
    """A design file of the project: its text, or a picture when the model sees pictures."""
    try:
        path = resolve_workspace_path(root, where)
        kind = quick_spec.design_source(path.name, can_see_pictures=can_see_pictures)
    except (
        ValueError
    ) as exc:  # Its message already says what to do, such as "use a model that sees".
        raise RuntimeError(str(exc)) from exc
    except (RuntimeError, OSError) as exc:
        raise RuntimeError(t("This design file cannot be used: {name}", name=where)) from exc
    if not path.is_file():
        raise RuntimeError(t("This design file cannot be read: {name}", name=where))
    if kind == "picture":
        return "", images.load_image(path)
    if path.stat().st_size > quick_spec.MAX_INPUT * 10:
        raise RuntimeError(t("This design file cannot be read: {name}", name=where))
    return path.read_text(encoding="utf-8", errors="replace"), None


async def picture_ask(
    gateway: Any, model: str, system: str, text: str, picture: Dict[str, str]
) -> Tuple[str, float]:
    """One request with a picture in it, sent the way a picture typed in chat is."""
    response = await gateway.execute_request(
        GatewayRequest(
            prompt=text,
            system_prompt=system,
            model_name=model,
            max_tokens=4_096,
            timeout_seconds=120.0,
            messages=[AnkaMessage(MessageRole.USER, text, metadata={"images": [picture]})],
        )
    )
    return response.text, float(response.cost_usd or 0.0)


async def make_draft(
    screen: Any,
    console: Console,
    ask: Ask,
    root: Path,
    idea: str,
    design: str = "",
) -> bool:
    """Draft goal.md for a new spec, show it, and keep it only with a yes. True when approved.

    The spec name comes from the model, or from the idea when the model gives none. A spec that
    has requirements, or a draft that is there already, is not written over.
    """
    reply, _cost = await ask(draft.SYSTEM, draft.request_for(idea, design))
    value = draft.parse_draft(reply)
    if value is None:
        raise RuntimeError(
            t(
                "The reply had no goal line. Say the idea again, or write {file} yourself",
                file=draft.FILE,
            )
        )
    name = value.name or quick_spec.quick_name(idea)
    if not name:
        raise RuntimeError(t("Usage: {usage}", usage="/spec draft <idea>"))
    spec = specs.open_spec(root, name)
    if spec.path(specs.REQUIREMENTS).is_file():
        raise RuntimeError(
            t(
                "The spec {name} has its requirements already. /spec run {name} works on it",
                name=name,
            )
        )
    if draft.has_draft(spec.folder):
        raise RuntimeError(
            t("The spec {name} has a goal already. /spec new {name} works on it", name=name)
        )
    await _questions(screen, console, value)
    text = draft.render(value)
    spec.folder.mkdir(parents=True, exist_ok=True)  # Only a reply that has a goal makes the folder.
    draft.write(spec.folder, text)
    _show(console, text)
    choice = await screen.choose_async(
        t("Is this the goal of {name}?", name=name),
        [
            Option("yes", t("Yes, go on to the requirements"), key="y"),
            Option("", t("Not yet, I want changes"), key="n"),
        ],
    )
    if not choice:
        hint = t(
            "Edit {path}, then /spec new {name} asks once more.",
            path=printable(spec.relative(draft.FILE)),
            name=name,
        )
        console.print(Text(hint, LOOK.muted))
        return False
    draft.approve(spec.folder, text)
    console.print(Text.assemble(("✓ ", LOOK.good), printable(spec.relative(draft.FILE))))
    return True


async def gate(screen: Any, console: Console, folder: Path, name: str) -> Tuple[bool, str]:
    """Whether the spec may go on, and the approved draft to give the requirements ("" if none).

    No draft means nothing to ask. A draft that was changed since its yes is shown again.
    """
    if not draft.has_draft(folder):
        return True, ""
    text = (folder / draft.FILE).read_text(encoding="utf-8")
    if draft.is_approved(folder):
        return True, text
    _show(console, text)
    choice = await screen.choose_async(
        t("Is this goal still right for {name}?", name=name),
        [
            Option("yes", t("Yes, go on"), key="y"),
            Option("", t("No, stop here"), key="n"),
        ],
    )
    if not choice:
        console.print(Text(t("Nothing was changed."), LOOK.muted))
        return False, ""
    draft.approve(folder, text)
    return True, text
