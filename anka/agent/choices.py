# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Choices the model made for the user, where the request left something open.

A request always leaves something open, such as what an empty value means. The model reports
such a choice with ``note_choice``; the user sees it at the end and may change it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Sequence

from anka.cli.language import t

MAX_TEXT = 160
MAX_PER_TASK = 5


@dataclass(frozen=True)
class Choice:
    question: str  # The open point, as a question
    chosen: str  # What Anka did
    other: str  # The option the user could have had instead
    path: str = ""  # The file where it is, relative to the project
    line: int = 0

    def place(self) -> str:
        if not self.path:
            return ""
        return f"{self.path}:{self.line}" if self.line else self.path

    def text(self) -> str:
        """One line for the user, such as "Empty values count as not set (other option: ...)"."""
        line = t("{chosen} (other option: {other})", chosen=self.chosen, other=self.other)
        return f"{line} - {self.place()}" if self.place() else line

    def shown(self) -> Dict[str, Any]:
        """What the desktop card and the editor get: the fields, the line, and the follow-up."""
        return {**self.to_dict(), "text": self.text(), "request": self.follow_up()}

    def follow_up(self) -> str:
        """The request that changes this one choice, and only it."""
        where = f" Place: {self.place()}." if self.place() else ""
        # Only words the user saw in the list: the question is the model's own, and not shown.
        return (
            f'You chose this: "{self.chosen}". Do this instead: "{self.other}".{where} '
            "Change only this point and nothing else. Then give your complete final answer again."
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "question": self.question,
            "chosen": self.chosen,
            "other": self.other,
            "path": self.path,
            "line": self.line,
        }


def clean(value: Any) -> str:
    """Plain text of one line, shortened: no markup, no control characters."""
    text = "".join(char if char.isprintable() else " " for char in str(value))
    return " ".join(text.split())[:MAX_TEXT]


def from_args(args: Dict[str, Any]) -> Choice:
    """Read what the model sent; raise ValueError when a text the user needs is missing."""
    texts = {name: clean(args.get(name, "")) for name in ("question", "chosen", "other")}
    if not all(texts.values()):
        raise ValueError("question, chosen and other must each say something")
    path = clean(args.get("path", "")).replace("\\", "/").removeprefix("./")
    try:
        line = max(0, int(args.get("line") or 0))
    except (TypeError, ValueError):
        line = 0
    return Choice(texts["question"], texts["chosen"], texts["other"], path, line)


def settle(items: Iterable[Choice], request: str, changed: Sequence[str]) -> List[Choice]:
    """Keep the choices the user needs: in the change, new, not answered by the request."""
    if not changed:
        return []  # An answer or a plan decided nothing yet.
    kept: List[Choice] = []
    seen: set[tuple[str, str]] = set()
    asked = " ".join(request.split()).casefold()
    for item in items:
        if item.path and item.path not in changed:
            continue  # Not in this change, so the user cannot find it here.
        key = (item.question.casefold(), item.chosen.casefold())
        if key in seen or item.chosen.casefold() in asked:
            continue  # Said twice, or the request already says it.
        seen.add(key)
        kept.append(item)
    return kept[:MAX_PER_TASK]


def merge(*groups: Iterable[Choice]) -> List[Choice]:
    """Several groups of choices of one task, as one: no repeats, at most the task's limit."""
    kept: List[Choice] = []
    seen: set[tuple[str, str]] = set()
    for item in (item for group in groups for item in group):
        key = (item.question.casefold(), item.chosen.casefold())
        if key not in seen:
            seen.add(key)
            kept.append(item)
    return kept[:MAX_PER_TASK]


def from_dicts(items: Iterable[Dict[str, Any]]) -> List[Choice]:
    """Read choices kept with a conversation; anything not in the shape is left out."""
    found: List[Choice] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            found.append(from_args(item))
        except ValueError:
            continue
    return found


def numbered(items: Sequence[Choice]) -> List[str]:
    """The lines the user reads, numbered from 1."""
    return [f"{number}. {item.text()}" for number, item in enumerate(items, start=1)]


def chosen_by(items: Sequence[Choice], number: str) -> Choice:
    """The choice a user meant by its number; raise ValueError when there is none."""
    if not number.isdigit() or not 1 <= int(number) <= len(items):
        raise ValueError(f"there is no choice {number}")
    return items[int(number) - 1]


CHOICE_SPEC: Dict[str, Any] = {
    "name": "note_choice",
    "description": (
        "Tell the user a choice you made because their request did not say: for example what an "
        "empty value means, or which name a new file gets. Give the question, what you chose, and "
        "the other option. Only for choices the user could notice and may want to change. Not "
        "for names of variables, and not for what the request already says. Call it once per "
        f"choice, at most {MAX_PER_TASK} per task."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "The open point, as a short question"},
            "chosen": {"type": "string", "description": "What you did"},
            "other": {"type": "string", "description": "The other option the user could have"},
            "path": {"type": "string", "description": "File where it is, if there is one"},
            "line": {"type": "integer", "description": "Line in that file, if there is one"},
        },
        "required": ["question", "chosen", "other"],
    },
}
