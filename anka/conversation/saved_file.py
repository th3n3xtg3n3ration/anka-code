# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A conversation saved as one JSON file that Anka opens again.

The file holds the requests and answers only: no tool output, no paths of the user's home, no
settings, no keys. Keys and secrets are masked the same way as on the screen. Opening a file
reads it; what it says is data, and it gives no right to anything: no tool, no setting, no change.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any, Dict, List

from anka.conversation.export import export_name
from anka.conversation.session import ConversationSession
from anka.screen.privacy import clean_text, redact

FORMAT = "anka-conversation"
VERSION = 1
# A file this large is not a conversation Anka wrote; refused before it is read.
MAX_BYTES = 5_000_000
MAX_TEXT = 200_000
MAX_TURNS = 5_000


def document(session: ConversationSession) -> Dict[str, Any]:
    turns = [
        {
            "request": redact(turn.user_prompt)[:MAX_TEXT],
            "answer": redact(turn.assistant_response)[:MAX_TEXT],
            "model": clean_text(turn.model_name, 100),
        }
        for turn in session.turns
    ]
    return {
        "format": FORMAT,
        "version": VERSION,
        "created": session.created_at[:19],
        "turns": turns,
    }


def default_name(session: ConversationSession) -> str:
    return export_name(session).removesuffix(".md") + ".anka.json"


def save(path: Path, session: ConversationSession) -> None:
    """Write a new file; an existing one is never replaced, and a half-written one never appears.

    The text goes to a temporary file first, and only a link makes it the new name: a link fails
    when the name is taken, and an interruption before it leaves no file under the name.
    """
    text = json.dumps(document(session), ensure_ascii=False, indent=2) + "\n"
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temporary, "x", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def load(path: Path) -> List[Dict[str, str]]:
    """The turns of a saved file, checked; a file of any other kind is refused with a plain reason."""
    if not path.is_file():
        raise ValueError(f"not a file: {path.name}")
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("the file is too large to be a saved conversation")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("the file is not a saved conversation") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("version") != VERSION:
        raise ValueError("the file is not a saved conversation of this version")
    turns = data.get("turns")
    if not isinstance(turns, list) or len(turns) > MAX_TURNS:
        raise ValueError("the file has no usable list of requests and answers")
    shown = []
    for turn in turns:
        if not isinstance(turn, dict) or not all(
            isinstance(turn.get(key, ""), str) for key in ("request", "answer", "model")
        ):
            raise ValueError("one request or answer in the file is not text")
        shown.append(
            {
                "request": clean_text(turn.get("request", ""), MAX_TEXT),
                "answer": clean_text(turn.get("answer", ""), MAX_TEXT),
                "model": clean_text(turn.get("model", ""), 100),
            }
        )
    return shown
