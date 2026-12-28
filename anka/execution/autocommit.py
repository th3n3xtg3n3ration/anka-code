# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Commit what a console request changed, when ``git.auto_commit`` is on.

Only the paths the request changed are committed. A file that already had changes
before the request, a file someone else saved while it ran, and a file that Git
ignores are left out. Staged work of the user is not committed either.

Git runs as every other Anka call runs it: the repository's hooks are off and so is
fsmonitor. That also means the user's own Git hooks, such as a pre-commit check, do
not run for these commits. Nothing is pushed.

A repository can set its own filters or signing programs in its ``.git/config``, and
Git would start them. Such a repository is refused before any Git command that reads
files runs.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Iterable, List, NamedTuple, Optional, Sequence, Set

from anka.execution.process import GIT

TIMEOUT_SECONDS = 60
SUMMARY_CHARACTERS = 72
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# Settings that make Git start a program: content filters and the signing program.
PROGRAM_KEYS = r"^(filter\..+\.(clean|smudge|process)|gpg(\..+)?\.program)$"


class Refused(RuntimeError):
    """The repository's own settings would start programs; ``keys`` names them."""

    def __init__(self, keys: Sequence[str]) -> None:
        super().__init__("the repository's Git settings start programs")
        self.keys = list(keys)


class Start(NamedTuple):
    """What is dirty before a request; None when no commit can be made this time."""

    dirty: Optional[Set[str]]
    refused: List[str]


class Result(NamedTuple):
    committed: List[str]
    left_out: List[str]


def _run(
    root: Path, arguments: Sequence[str], data: str = "", literal: bool = True
) -> subprocess.CompletedProcess:
    stdin = {"input": data} if data else {"stdin": subprocess.DEVNULL}
    # Paths that are not pathspecs (check-ignore's) are rejected with literal set.
    prefix = ["--literal-pathspecs"] if literal else []
    return subprocess.run(
        [*GIT, *prefix, "--no-pager", *arguments],
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=TIMEOUT_SECONDS,
        check=False,
        **stdin,
    )


def _git(root: Path, *arguments: str, data: str = "") -> str:
    result = _run(root, arguments, data)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "git failed")
    return result.stdout


def _program_keys(root: Path) -> List[str]:
    """Read the repository's own settings first; this runs no program."""
    result = _run(
        root, ("config", "--local", "--includes", "--name-only", "--get-regexp", PROGRAM_KEYS)
    )
    if result.returncode == 1:  # Nothing matched.
        return []
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "git config failed")
    return result.stdout.split()


def start(root: Path) -> Start:
    """The dirty files now, or why this folder gets no automatic commit."""
    try:
        keys = _program_keys(root)
        if keys:
            return Start(None, keys)
        top = _git(root, "rev-parse", "--show-toplevel").strip()
        if Path(top).resolve() != root.resolve():
            return Start(None, [])  # Paths of a repository above would not match the request's.
        listed = _git(
            root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all"
        )
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return Start(None, [])
    return Start({entry[3:] for entry in listed.split("\0") if entry}, [])


def commit_turn(
    root: Path,
    changed: Iterable[str],
    dirty_before: Set[str],
    mixed: Iterable[str],
    request: str,
) -> Result:
    """Commit the changed files that were clean before the request, and say what was left out."""
    keys = _program_keys(root)  # Again: the repository may have changed meanwhile.
    if keys:
        raise Refused(keys)
    mixed_set = set(mixed)
    candidates = sorted(
        {path for path in changed if path not in dirty_before and path not in mixed_set}
    )
    if not candidates:
        return Result([], sorted(mixed_set & set(changed)))
    # check-ignore lists only untracked paths that a rule ignores; exit 1 means none.
    ignored_run = _run(
        root, ("check-ignore", "-z", "--stdin"), "\0".join(candidates) + "\0", literal=False
    )
    if ignored_run.returncode not in (0, 1):
        raise RuntimeError(ignored_run.stderr.strip() or "git check-ignore failed")
    ignored = [item for item in ignored_run.stdout.split("\0") if item]
    paths = [path for path in candidates if path not in ignored]
    left_out = sorted({*ignored, *(mixed_set & set(changed))})
    if not paths:
        return Result([], left_out)
    # Only these paths go into the commit, whatever else the user has staged.
    _git(root, "add", "--", *paths)
    line = CONTROL.sub(" ", " ".join(request.split()))[:SUMMARY_CHARACTERS]
    _git(root, "commit", "-q", "-m", f"Anka: {line or 'changes'}", "--", *paths)
    return Result(paths, left_out)


# The answer to "commit at the end of each task?" for one project. It is kept in the person's own
# config folder, never in the project, so a project's files cannot switch commits on.
CHOICE_FILE = "autocommit.json"
YES = "yes"
NEVER = "never"


def _choice_store() -> Path:
    from anka.workspace import config_root

    return config_root() / CHOICE_FILE


def saved_choice(root: Path) -> Optional[str]:
    """The kept answer for this project: "yes", "never", or None when it was never decided."""
    import json

    try:
        data = json.loads(_choice_store().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    value = data.get(str(root.resolve()))
    return value if value in (YES, NEVER) else None


def save_choice(root: Path, value: str) -> None:
    """Keep the answer for this project; any other value is refused."""
    import json

    from anka.workspace import atomic_write, config_root

    if value not in (YES, NEVER):
        raise ValueError(value)
    try:
        data = json.loads(_choice_store().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data[str(root.resolve())] = value
    config_root().mkdir(parents=True, exist_ok=True)
    atomic_write(_choice_store(), json.dumps(data, indent=2).encode("utf-8"))
