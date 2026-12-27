# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The next edit while the user types: one short completion from a model on this computer.

Nothing is kept: the request is read, one answer is asked from the local model within the
time given, and the answer is returned. Files whose names suggest secrets are never sent, and
neither is a file of a model that is not on this computer. The editor asks for this only when
the user switched it on (see editors/vscode).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Tuple

from anka.models.adapters.local_ollama import LOCAL_PREFIX, complete_once

MAX_BEFORE = 4_000
MAX_AFTER = 1_500
MAX_RECENT = 5
MAX_RECENT_CHARS = 300
MAX_FILE_CHARS = 300
MAX_SUGGESTION = 200
SECONDS = 2.0
# The same names as editors/vscode/nextedit.js: keep the two lists equal.
PRIVATE_NAME = re.compile(
    r"(^|[\\/])(\.env[^\\/]*|[^\\/]*\.(pem|key|p12|pfx|kdbx)|id_(rsa|ed25519|ecdsa|dsa)[^\\/]*"
    r"|[^\\/]*(secret|credential|password|passwd|token|private)[^\\/]*)$",
    re.I,
)
PRIVATE_FOLDER = re.compile(r"(^|[\\/])(\.anka|\.git|\.ssh|\.aws|\.gnupg)([\\/]|$)", re.I)


def is_private(file: str) -> bool:
    return bool(PRIVATE_NAME.search(file) or PRIVATE_FOLDER.search(file))


def clean(data: Any) -> Dict[str, Any]:
    """The request as the command reads it; a field too large or of the wrong kind is refused."""
    if not isinstance(data, dict):
        raise ValueError("the request must be one JSON object")
    file = str(data.get("file") or "")[:MAX_FILE_CHARS]
    before = str(data.get("before") or "")
    after = str(data.get("after") or "")
    recent = data.get("recent") or []
    if not isinstance(recent, list):
        raise ValueError("recent must be a list of texts")
    recent = [str(item)[:MAX_RECENT_CHARS] for item in recent[:MAX_RECENT]]
    return {
        "file": file,
        "before": before[-MAX_BEFORE:],
        "after": after[:MAX_AFTER],
        "recent": recent,
        "model": str(data.get("model") or ""),
    }


def prompt_for(data: Dict[str, Any]) -> str:
    edits = "".join(f"- {item}\n" for item in data["recent"]) or "- none\n"
    return (
        "Complete the code at the cursor. Write only the text that goes at the cursor "
        "(at most three lines), with no explanation and no code fence.\n"
        f"File: {data['file']}\n"
        f"Recent edits:\n{edits}"
        f"Code:\n{data['before']}<CURSOR>{data['after']}\n"
        "Text at <CURSOR>:\n"
    )


def completion_text(raw: str) -> str:
    """The answer as text to insert: no fence, no second paragraph, and a short line."""
    text = re.sub(r"```[A-Za-z0-9_+-]*", "", raw).strip("\n")
    text = text.split("\n\n", 1)[0].rstrip()
    return text[:MAX_SUGGESTION] if text.strip() else ""


def suggest(data: Dict[str, Any], timeout: float = SECONDS) -> Tuple[str, str]:
    """(text, reason): the text to offer, or why there is none."""
    if not data["model"].startswith(LOCAL_PREFIX):
        return "", "not a model on this computer"
    if is_private(data["file"]):
        return "", "a private file"
    text = completion_text(complete_once(data["model"], prompt_for(data), timeout=timeout))
    return (text, "") if text else ("", "no answer in time")
