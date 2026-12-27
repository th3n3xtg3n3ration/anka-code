# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Hands a finished conversation to the user's own script, which keeps it where they like.

The command comes from the user's global settings only (``conversation_script``), as a list of
words: it is started without a shell. It gets the conversation as JSON on standard input: requests
and answers, never tool output, settings or keys. Keys are left out of its environment too. A
conversation is handed over once per state; a failing script loses nothing, the conversation file
stays where it is.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from anka.conversation.session import ConversationSession
from anka.workspace import atomic_write

TIMEOUT_SECONDS = 60
# Only the end of an error message is shown; a script may print a lot.
MAX_SHOWN = 300
FORMAT = "anka-conversation-1"
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|AUTH|COOKIE", re.IGNORECASE)


@dataclass
class Outcome:
    status: str  # "stored", "unchanged", "skipped" or "failed"
    detail: str = ""


def payload(session: ConversationSession, project: str) -> Dict[str, Any]:
    """The conversation as the script sees it: what was asked and what was answered."""
    return {
        "format": FORMAT,
        "session_id": session.session_id,
        "project": project,
        "created_at": session.created_at,
        "title": session.title,
        "turns": [
            {
                "request": turn.user_prompt,
                "answer": turn.assistant_response,
                "model": turn.model_name,
                "time": turn.timestamp,
            }
            for turn in session.turns
        ],
    }


def _marker(storage_dir: Path, session_id: str) -> Path:
    return storage_dir / f"{session_id}.stored"


def _stored_turns(marker: Path) -> Optional[int]:
    try:
        return int(marker.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _environment() -> Dict[str, str]:
    return {name: value for name, value in os.environ.items() if not SECRET_NAME.search(name)}


def run(
    command: List[str],
    session: ConversationSession,
    project: str,
    storage_dir: Path,
    config_dir: Path,
) -> Outcome:
    """Hand the conversation to the script, unless it was handed over in this state already."""
    if not command or not session.turns:
        return Outcome("skipped")
    marker = _marker(storage_dir, session.session_id)
    if _stored_turns(marker) == len(session.turns):
        return Outcome("unchanged")
    text = json.dumps(payload(session, project), ensure_ascii=False, indent=2)
    try:
        done = subprocess.run(
            command,
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
            cwd=str(config_dir),
            env=_environment(),
            shell=False,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Outcome("failed", f"timeout after {TIMEOUT_SECONDS} s")
    except OSError as exc:
        return Outcome("failed", " ".join(str(exc).split())[:MAX_SHOWN])
    if done.returncode != 0:
        errors = done.stderr.decode("utf-8", "replace").strip()
        return Outcome("failed", f"exit {done.returncode}: {errors[-MAX_SHOWN:]}")
    # Written only after success, so a failed run is tried again at the next chance.
    atomic_write(marker, str(len(session.turns)).encode("utf-8"))
    return Outcome("stored", " ".join(done.stdout.decode("utf-8", "replace").split())[:MAX_SHOWN])
