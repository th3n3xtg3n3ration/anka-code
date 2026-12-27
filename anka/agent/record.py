# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A lasting list of what the agent did and what was allowed or refused, one file per project.

The file lives in the user's own data folder, never in the project, so a project cannot take it
along or empty it. Each line is one JSON object. Keys, secrets and file contents never go in: a
call keeps its command or its path, and the words of an answer are cut short and masked. The
file is kept at about 1 MB, with one older part. A line cut off by an interruption is skipped by
the reader, so a half-written line never hides the others.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from anka.cli.language import t
from anka.execution.checkpoint import sha256
from anka.screen.privacy import clean_text, hide_known
from anka.workspace import config_root

MAX_BYTES = 1_000_000
TEXT_MAX = 300
ANSWER_MAX = 120
SUFFIX = ".jsonl"


def _secrets() -> List[str]:
    """Known keys, read when a line is first written: an empty list when none can be read."""
    try:
        from anka.cli.machine import known_secrets

        return known_secrets()
    except Exception:  # Unreadable keys must not stop a record; the masks below still apply.
        return []


def clean(text: Any, limit: int, secrets: Sequence[str]) -> str:
    """Shorten a text and hide keys in it, before it is written."""
    return clean_text(hide_known(str(text), secrets), limit)


class Record:
    """Append what happened in one project; reading gives the newest lines first."""

    def __init__(self, root_path: Path, path: Optional[Path] = None) -> None:
        self.key = str(root_path.resolve())
        self.path = path or config_root() / "record" / f"{sha256(self.key.encode())[:16]}{SUFFIX}"
        self._secrets: Optional[List[str]] = None

    def add(self, kind: str, text: str, answer: str, by: str = "") -> None:
        """Write one line. A file that cannot be written must not stop the work, so no error leaves."""
        if self._secrets is None:
            self._secrets = _secrets()
        entry = {
            "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "kind": clean(kind, 40, self._secrets),
            "text": clean(text, TEXT_MAX, self._secrets),
            "answer": clean(answer, ANSWER_MAX, self._secrets),
            "by": clean(by, 40, self._secrets),
        }
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if self.path.exists() and self.path.stat().st_size > MAX_BYTES:
                os.replace(self.path, self.path.with_name(self.path.stem + ".1" + SUFFIX))
            with open(self.path, "ab") as handle:
                # A line cut off before its end must not take the next line with it.
                if handle.tell() and not self._ends_with_newline():
                    handle.write(b"\n")
                handle.write(line.encode("utf-8"))
                handle.flush()
        except OSError:
            return

    def _ends_with_newline(self) -> bool:
        with open(self.path, "rb") as handle:
            handle.seek(-1, os.SEEK_END)
            return handle.read(1) == b"\n"

    def recent(self, limit: int = 50) -> List[Dict[str, str]]:
        """The newest lines, oldest first; lines that are not whole JSON objects are skipped."""
        found: List[Dict[str, str]] = []
        for name in (self.path.with_name(self.path.stem + ".1" + SUFFIX), self.path):
            try:
                lines = name.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    found.append({str(key): str(value) for key, value in item.items()})
        return found[-limit:] if limit > 0 else found

    def shown(self, limit: int = 30) -> List[str]:
        """The newest lines as the console shows them, or one line saying there are none."""
        found = self.recent(limit)
        if not found:
            return [t("Nothing is recorded for this project yet.")]
        return [
            f"{item.get('time', '')}  {item.get('answer', ''):<8}  {item.get('kind', '')}: "
            f"{item.get('text', '')}"
            for item in found
        ]
