"""What a task wants to do to files."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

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
