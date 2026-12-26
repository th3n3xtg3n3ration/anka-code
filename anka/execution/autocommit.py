"""Commit what a console request changed, when ``git.auto_commit`` is on.

Only the paths the request changed are committed, and never a file that already had
changes before it, since those are the user's own. Git runs the way every other Anka
call runs it: repository hooks are off and fsmonitor is off, so a repository cannot
start programs through them. Nothing is pushed and ``--no-verify`` is never used.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Iterable, Optional, Set

from anka.execution.process import GIT

TIMEOUT_SECONDS = 60
SUMMARY_CHARACTERS = 72
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        [*GIT, "--literal-pathspecs", "--no-pager", *arguments],
        cwd=root,
        capture_output=True,
        text=True,
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "git failed")
    return result.stdout


def snapshot(root: Path) -> Optional[Set[str]]:
    """The files with changes now; None when the folder is not the top of a repository."""
    try:
        top = _git(root, "rev-parse", "--show-toplevel").strip()
        if Path(top).resolve() != root.resolve():
            return None  # Paths of a repository above would not match the request's.
        listed = _git(
            root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all"
        )
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return None
    return {entry[3:] for entry in listed.split("\0") if entry}


def commit_turn(root: Path, changed: Iterable[str], dirty_before: Set[str], request: str) -> list:
    """Commit the changed files that were clean before the request; return what was committed."""
    paths = sorted({path for path in changed if path not in dirty_before})
    if not paths:
        return []
    # Only these paths go into the commit, whatever else is staged by the user.
    _git(root, "add", "--", *paths)
    line = CONTROL.sub(" ", " ".join(request.split()))[:SUMMARY_CHARACTERS]
    _git(root, "commit", "-q", "-m", f"Anka: {line or 'changes'}", "--", *paths)
    return paths
