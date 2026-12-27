# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""An unattended run that meets an action only the user may allow waits for the user.

A grant is for one task and one exact action; it is used once and lapses after a day. The
action is written as data (its kind, its full text, its folder) and fingerprinted, so that a
grant never fits a different action.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional

from anka.cli.language import t

GRANT_SECONDS = 24 * 60 * 60
PREVIEW = 600


def refusal_hint() -> str:
    """Shown when parking is off: the run refuses, and says how to let it wait instead."""
    return t("Set unattended.ask to park in the settings to let the task wait for you instead.")


class ParkRequested(Exception):
    """Raised inside an unattended run: the action needs the user, so the run stops here.

    It is not a ToolError on purpose: no tool may catch it and carry on with the model."""

    def __init__(self, refusal: Dict[str, Any]) -> None:
        super().__init__("the task waits for the user")
        self.refusal = refusal


def action(kind: str, text: str, folder: str = "", access: str = "") -> Dict[str, Any]:
    """The action as data: what kind it is, its full text, the folder it runs in, and for a command
    the access it runs with ("full" is outside the sandbox). The access is part of the fingerprint."""
    return {"kind": str(kind), "text": str(text), "folder": str(folder), "access": str(access)}


def edit_action(path: str, before: Optional[bytes], after: Optional[bytes]) -> Dict[str, Any]:
    """An edit that needs a yes: its file, the hash of the file before and of the content after.

    A yes holds for this exact change only; a change to the content gives another fingerprint.
    ``path`` and ``preview`` tell the user what it is, and are not part of the fingerprint."""
    text = f"{path}\nbefore {_digest(before)}\nafter {_digest(after)}"
    refusal = dict(action("edit", text, ""))
    refusal["path"] = str(path)
    refusal["preview"] = "" if after is None else after[:PREVIEW].decode("utf-8", "replace")
    # The changed lines, for a chat to show the owner exactly what a yes covers. Only kept when short.
    lines = _changed_lines(before, after)
    refusal["changed_count"] = len(lines)
    body = "\n".join(lines)
    refusal["changed"] = body if len(body) <= CHANGED_MAX else ""
    return refusal


def _digest(data: Optional[bytes]) -> str:
    return "none" if data is None else hashlib.sha256(data).hexdigest()


CHANGED_MAX = 5000


def _changed_lines(before: Optional[bytes], after: Optional[bytes]) -> List[str]:
    """The lines an edit adds (+) or removes (-), without context, from the two versions."""
    import difflib

    old = (before or b"").decode("utf-8", "replace").splitlines()
    new = (after or b"").decode("utf-8", "replace").splitlines()
    return [
        line
        for line in difflib.unified_diff(old, new, lineterm="", n=0)
        if line[:1] in ("+", "-") and not line.startswith(("+++", "---"))
    ]


def question_sentence(question: Dict[str, Any]) -> str:
    """What a waiting task wants, in one line for a notice or a list."""
    kind = str(question.get("kind", ""))
    if kind == "edit":
        return t("it wants to change {path}", path=_line(question.get("path", "")))
    if kind == "conflict":
        return t(
            "both of you changed {files}: go on with yours and let the task redo its part, or stop?",
            files=_line(question.get("text", "")),
        )
    return t("it wants to do this: {text}", text=_line(question.get("text", "")))


def _line(value: Any) -> str:
    return " ".join(str(value or "").split())[:120]


def conflict_action(files: List[str]) -> Dict[str, Any]:
    """Both the user and the task changed these files in the same lines: the user decides."""
    refusal = dict(action("conflict", ", ".join(files), ""))
    refusal["files"] = [str(item) for item in files]
    refusal["path"] = refusal["files"][0] if files else ""
    return refusal


def fingerprint(refusal: Dict[str, Any]) -> str:
    """Identifies one exact action; any change to its kind, text or folder changes it."""
    picked = action(
        refusal.get("kind", ""),
        refusal.get("text", ""),
        refusal.get("folder", ""),
        refusal.get("access", ""),
    )
    data = json.dumps(picked, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()
