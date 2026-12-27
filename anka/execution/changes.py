# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What a task wants to do to files."""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

# Files that decide which tests run, and how.
TEST_SETTINGS = {
    "conftest.py",
    "package.json",
    "pyproject.toml",
    "pytest.ini",
    ".pytest.ini",
    "setup.cfg",
    "tox.ini",
}


@dataclass
class FileChange:
    """New content for one file; None stands for "does not exist"."""

    path: str
    before: Optional[bytes]
    after: Optional[bytes]
    # Permissions of a new file; an existing one keeps its own.
    mode: int = 0o644
    # What the diff shows, when the file's bytes are not what a person reads (a notebook).
    readable: Optional[Tuple[str, str]] = None

    @staticmethod
    def _text(data: Optional[bytes]) -> str:
        return (data or b"").decode("utf-8", errors="replace")

    @property
    def is_binary(self) -> bool:
        return b"\0" in (self.before or b"") or b"\0" in (self.after or b"")

    # The names the diff renderer expects.
    @property
    def original(self) -> str:
        return self._text(self.before)

    @property
    def content(self) -> str:
        return self._text(self.after)

    @property
    def verb(self) -> str:
        if self.before is None:
            return "Create"
        return "Delete" if self.after is None else "Edit"


def is_test_file(file_path: str) -> bool:
    """Recognize the usual test file layouts for the supported ecosystems."""
    path = Path(file_path)
    name = path.name.lower()
    return (
        name.startswith("test_")
        or name == "conftest.py"
        or path.stem.lower().endswith(("_test", ".test", ".spec"))
        or any(part.lower() in {"tests", "test", "__tests__"} for part in path.parts[:-1])
    )


def decides_tests(file_path: str) -> bool:
    """Return True for tests and for the settings that select them."""
    return is_test_file(file_path) or Path(file_path).name.lower() in TEST_SETTINGS


def as_patch(changes: Sequence[FileChange]) -> str:
    """Write the changes as a patch that ``git apply`` accepts."""
    parts: List[str] = []
    for change in changes:
        path = change.path
        lines = [f"diff --git a/{path} b/{path}\n"]
        if change.before is None:
            lines.append(f"new file mode 100{change.mode:o}\n")
        elif change.after is None:
            # The mode is not known here; Git only warns when it differs.
            lines.append("deleted file mode 100644\n")
        if change.is_binary:
            lines.append(f"Binary files a/{path} and b/{path} differ\n")
        else:
            # Split at \n only, as Git does; form feeds and the like are content.
            old_text, new_text = change.readable or (change.original, change.content)
            body = difflib.unified_diff(
                _lines(old_text),
                _lines(new_text),
                "/dev/null" if change.before is None else f"a/{path}",
                "/dev/null" if change.after is None else f"b/{path}",
            )
            for line in body:
                lines.append(
                    line if line.endswith("\n") else f"{line}\n\\ No newline at end of file\n"
                )
        parts += lines
    return "".join(parts)


def _lines(text: str) -> List[str]:
    lines = [f"{line}\n" for line in text.split("\n")]
    lines[-1] = lines[-1][:-1]
    return lines if lines[-1] else lines[:-1]
