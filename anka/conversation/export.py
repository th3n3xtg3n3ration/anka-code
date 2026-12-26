# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Write a conversation as a Markdown document."""

from __future__ import annotations

import re
from pathlib import Path

from anka.conversation.session import ConversationSession


def as_markdown(session: ConversationSession, project: str) -> str:
    """Return requests and answers; tool output stays out, it can hold anything."""
    created = session.created_at[:16].replace("T", " ")
    parts = [f"# {project}: conversation with Anka", f"{created} UTC"]
    for turn in session.turns:
        quoted = "\n".join(f"> {line}".rstrip() for line in turn.user_prompt.strip().splitlines())
        parts += [quoted, turn.assistant_response.strip() or "(no answer)"]
        if turn.model_name:
            parts.append(f"*{turn.model_name}*")
    return "\n\n".join(parts) + "\n"


def export_name(session: ConversationSession) -> str:
    """A file name that says what it was about."""
    words = re.findall(r"\w+", session.turns[0].user_prompt.lower())[:6]
    return f"anka-{session.created_at[:10]}-{'-'.join(words)[:50] or 'conversation'}.md"


def write_new(path: Path, text: str) -> None:
    """Never replace a file."""
    with open(path, "x", encoding="utf-8") as handle:
        handle.write(text)
