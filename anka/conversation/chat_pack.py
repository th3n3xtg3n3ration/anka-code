# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Packs the last request, the recent answers and the files of the last change, for another chat.

It goes to the clipboard on this computer only; nothing is sent. Files that the user hides from
the model, names that look like secrets (``.env``, credentials, ``anka.yaml``), and binary files
are left out and counted. Keys are hidden in every part, as in a shared conversation. Each part has
a size limit, so a long conversation cannot make the clipboard text unbounded.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from anka.cli.language import t
from anka.private_files import is_private
from anka.screen.privacy import hide_known, is_sensitive_name, redact
from anka.workspace import SIGN_IN_FOLDER, resolve_workspace_path

MAX_FILE_CHARS = 40_000
MAX_TOTAL_CHARS = 200_000
MAX_TURNS = 6
MAX_ANSWER_CHARS = 4_000


@dataclass
class Pack:
    text: str
    files: List[str] = field(default_factory=list)
    left_out: Dict[str, int] = field(default_factory=dict)
    hidden: int = 0


def _secret_values(environ: Dict[str, str]) -> List[str]:
    ends = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
    return [v for n, v in environ.items() if n.endswith(ends) and len(v) >= 8]


def _clean(text: str, secrets: Sequence[str]) -> str:
    return redact(hide_known(text, secrets))


def build(
    root: Path,
    request: str,
    answers: List[tuple],
    changed: Sequence[str],
    patterns: Optional[Sequence[str]],
    environ: Dict[str, str],
) -> Pack:
    """The text for another chat: request, recent turns, and the changed files that may be shared."""
    secrets = _secret_values(environ)
    pack = Pack(text="")
    parts: List[str] = [f"## {t('Request')}", _clean(request.strip(), secrets)]
    recent = answers[-MAX_TURNS:]
    if recent:
        parts.append(f"## {t('Recent answers')}")
        for asked, answered in recent:
            parts.append("> " + _clean(asked.strip(), secrets).replace("\n", "\n> "))
            parts.append(_clean(answered.strip(), secrets)[:MAX_ANSWER_CHARS])
    total = 0
    for relative in changed:
        # The sign-in sessions hold site cookies: never shared, whatever folder holds them.
        if is_private(relative, patterns) or SIGN_IN_FOLDER in Path(relative).parts:
            pack.left_out["private"] = pack.left_out.get("private", 0) + 1
            continue
        if is_sensitive_name(Path(relative).name):
            pack.left_out["sensitive"] = pack.left_out.get("sensitive", 0) + 1
            continue
        try:
            path = resolve_workspace_path(root, relative)
            raw = path.read_bytes() if path.is_file() else None
        except (
            OSError,
            ValueError,
            RuntimeError,
        ):  # RuntimeError: the path is outside the project.
            raw = None
        if raw is None or b"\x00" in raw:
            pack.left_out["binary or missing"] = pack.left_out.get("binary or missing", 0) + 1
            continue
        body = raw.decode("utf-8", errors="replace")[:MAX_FILE_CHARS]
        if total + len(body) > MAX_TOTAL_CHARS:
            pack.left_out["size"] = pack.left_out.get("size", 0) + 1
            continue
        cleaned = _clean(body, secrets)
        total += len(cleaned)
        pack.files.append(relative)
        parts.append(f"## {relative}\n```\n{cleaned}\n```")
    pack.text = "\n\n".join(parts) + "\n"
    pack.hidden = pack.text.count("[redacted]") + pack.text.count("[hidden]")
    return pack
