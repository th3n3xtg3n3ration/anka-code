# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What a paired chat app or phone may answer for a waiting task, and what it may not.

Shared by the chat answers (anka/cli/chat_approvals.py) and the answers from the phone
(anka/screen/phone_answers.py), so that both keep the same limits. A chat or phone may answer only
an edit inside the project, or a plain test or lint command with no shell operators that the danger
rules do not name as irreversible. Everything else (deletions, money, sending, keys and private files,
anything outside the project, conflicts, rules, and any time a company rule is in force) is answered
at the computer.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Optional

from anka.agent import hidden
from anka.agent.danger import undoable
from anka.agent.instructions import INSTRUCTION_FILES
from anka.agent.outside import SECRET_NAME
from anka.cli.language import t
from anka.company.rules import layers_for_run
from anka.private_files import is_private, patterns_for

PLAIN_PROGRAMS = (
    ("pytest",),
    ("python", "-m", "pytest"),
    ("ruff", "check"),
    ("ruff", "format", "--check"),
    ("mypy",),
)
PYTEST_FLAGS = frozenset({"-q", "-x", "-v", "--lf"})
PYTEST_WORD_FLAGS = frozenset({"-k", "-m"})
WORD = re.compile(r"[A-Za-z0-9_.\-]+")
MAX_FAILS = re.compile(r"--maxfail=\d{1,4}")
# Files that decide what runs, or what the work is allowed to do: a chat never answers for them.
PROTECTED_FILES = frozenset(
    name.casefold()
    for name in (
        "conftest.py",
        "setup.py",
        "setup.cfg",
        "pyproject.toml",
        "package.json",
        "makefile",
        "dockerfile",
        "tox.ini",
        "pytest.ini",
        "pipfile",
        "cargo.toml",
        ".bashrc",
        ".zshrc",
        ".profile",
        ".bash_profile",
        ".zprofile",
        ".pypirc",
        ".npmrc",
        ".netrc",
    )
) | {"agents.md", "claude.md", "anka.md", ".anka", ".anka.yaml", ".github"}
CHANGED_LINES_MAX = 40
SHOWN_MAX = 1000


def _company_in_force() -> bool:
    try:
        layers, _notes = layers_for_run()
    except Exception:  # Company rules that cannot be read: nothing is answered from a chat.
        return True
    return bool(layers)


def plain_command(text: str, folder: Path) -> bool:
    """A test or lint run whose every word is one of the listed ones: options from the list, node
    ids and paths that exist inside the project. Anything else is answered at the computer."""
    words = text.split()
    prefix = next((p for p in PLAIN_PROGRAMS if tuple(words[: len(p)]) == p), None)
    if prefix is None:
        return False
    program = "pytest" if "pytest" in prefix else prefix[0]
    rest = words[len(prefix) :]
    i = 0
    while i < len(rest):
        word = rest[i]
        if program == "pytest" and word in PYTEST_FLAGS:
            i += 1
            continue
        if program == "pytest" and word in PYTEST_WORD_FLAGS:
            if i + 1 >= len(rest) or not WORD.fullmatch(rest[i + 1]):
                return False
            i += 2
            continue
        if program == "pytest" and MAX_FAILS.fullmatch(word):
            i += 1
            continue
        if word.startswith("-") or not _project_path(word.split("::")[0], folder):
            return False
        i += 1
    return True


def _project_path(path: str, folder: Path) -> bool:
    """A relative path, with no "..", that exists inside the project."""
    if not path or path.startswith(("/", "~", "\\")) or ".." in Path(path).parts or ":" in path[:3]:
        return False
    try:
        target = (folder / path).resolve()
        target.relative_to(folder.resolve())
    except (ValueError, OSError):
        return False
    return target.exists()


def is_protected(path: str) -> bool:
    """A file that decides what runs or what the work may do, by name or by place."""
    parts = [part.casefold() for part in Path(path).parts]
    if not parts:
        return True
    name = parts[-1]
    if name.startswith(".git") or name.endswith(".sh") or name.endswith(".ps1"):
        return True
    if any(part in PROTECTED_FILES or part.endswith("hooks") for part in parts):
        return True
    return name in {item.casefold() for item in INSTRUCTION_FILES}


def eligible_reason(question: Dict[str, Any], folder: Path) -> str:
    """ "" when a chat may answer this question; otherwise a short word for why it is not."""
    if _company_in_force():
        return "company"
    kind = str(question.get("kind", ""))
    if kind == "command":
        access = str(question.get("access", ""))
        if access == "full":
            return "full"  # Outside the sandbox: the computer, always.
        if access != "write":
            return "access"  # Questions from before the access was kept, and anything else.
        text = str(question.get("text", "")).strip()
        if not plain_command(text, folder):
            return "command"
        if undoable(text):
            return "undoable"
        where = str(question.get("folder", ""))
        if where and not _inside(Path(where), folder):
            return "outside"
        return ""
    if kind == "edit":
        path = str(question.get("path", ""))
        rel = Path(path)
        # A leading slash is "absolute" for the reader on every system; Windows alone does not say so.
        if not path or rel.is_absolute() or rel.drive or path[0] in "/\\" or ".." in rel.parts:
            return "outside"
        if any(SECRET_NAME.search(part) for part in rel.parts):
            return "secret"
        if is_private(rel.as_posix(), patterns_for(folder)):
            return "private"
        if is_protected(rel.as_posix()):
            return "protected"
        if hidden.holds_key(str(question.get("preview", ""))):
            return "secret"
        changed = str(question.get("changed", ""))
        if hidden.holds_key(changed):
            return "secret"
        return ""
    return kind or "kind"


def chat_sentence(question: Dict[str, Any], folder: Path) -> Optional[str]:
    """What the owner reads in the chat about this question, every word the yes covers; None when
    it does not fit (the computer answers then): a command over 1000 characters, an edit with
    more than 40 changed lines, or no changed lines on record."""
    kind = str(question.get("kind", ""))
    if kind == "command":
        text = str(question.get("text", ""))
        if len(text) > SHOWN_MAX or hidden.holds_key(text):
            return None
        return t("it wants to run this command: {text}", text=text)
    if kind == "edit":
        changed = str(question.get("changed", ""))
        count = int(question.get("changed_count", 0) or 0)
        # A key in the raw lines goes to the computer; a saved value is shown masked.
        if not changed or count > CHANGED_LINES_MAX or hidden.holds_key(changed):
            return None
        shown = hidden.hide(changed, hidden.known_values())
        if len(shown) > SHOWN_MAX * 4:
            return None
        return t(
            "it wants to change {path}:\n{lines}", path=str(question.get("path", "")), lines=shown
        )
    return None


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
    except (ValueError, OSError):
        return False
    return True
