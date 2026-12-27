# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Consoles in their own Git worktree: one folder and one branch each, beside the main folder.

The folders live in the user's data folder, never inside the repository, and never under the
Anka settings folder: the sandbox hides that one from commands, so a worktree there could not
be read at all.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from anka.agent import setup_copy
from anka.cli.language import t
from anka.execution.isolation import user_environment
from anka.execution.process import GIT

BRANCH_PREFIX = "anka/"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
# Names that Windows does not allow as a file name, whatever the extension.
RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{number}" for number in range(1, 10)}
    | {f"lpt{number}" for number in range(1, 10)}
)
GIT_SECONDS = 60
# Programs write these again by themselves.
CACHES = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"})
FIRST_WORDS = ("calm", "bright", "quiet", "swift", "brave", "clear", "gentle", "keen", "steady")
SECOND_WORDS = ("otter", "falcon", "maple", "river", "cedar", "comet", "harbor", "meadow", "pine")


class WorktreeError(RuntimeError):
    """A reason, in plain words, why a worktree cannot be made or removed."""


@dataclass(frozen=True)
class Session:
    name: str
    branch: str
    path: Path  # The worktree itself.
    folder: Path  # Where the console starts: the same place inside the worktree as here.
    main: Path  # The main folder of the repository.
    base: str  # The commit the branch started from; empty when that is not known.
    notes: Tuple[str, ...] = ()  # What its setup did, line by line.


@dataclass(frozen=True)
class Outcome:
    removed: bool
    reasons: Tuple[str, ...] = ()  # Why the worktree is kept, in plain words.


@dataclass(frozen=True)
class _Entry:
    path: Path
    branch: str  # Empty when the worktree is detached.


def data_root() -> Path:
    """The per-user data folder of Anka, where the worktrees are kept."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base).expanduser() / "anka" / "worktrees"


def check_name(name: str) -> None:
    if not NAME.fullmatch(name) or name.casefold() in RESERVED:
        raise WorktreeError(
            t(
                "A worktree name uses letters, digits, - and _, starts with a letter or digit, "
                "and is at most 40 characters: {name}",
                name=name,
            )
        )


def generated_name() -> str:
    return f"{secrets.choice(FIRST_WORDS)}-{secrets.choice(SECOND_WORDS)}-{secrets.token_hex(2)}"


def _git(
    folder: Path,
    *args: str,
    extra: Optional[Dict[str, str]] = None,
    text: bool = True,
    data: Optional[str] = None,
) -> subprocess.CompletedProcess:
    # Git variables of the user's shell stay out: a repository must not pick the programs.
    env = {name: value for name, value in user_environment().items() if not name.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", **(extra or {}))
    try:
        return subprocess.run(
            [*GIT, *args],
            cwd=str(folder),
            capture_output=True,
            text=text,
            encoding="utf-8" if text else None,
            errors="replace" if text else None,
            timeout=GIT_SECONDS,
            env=env,
            input=data,
            stdin=None if data is not None else subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise WorktreeError(t("Git could not run: {problem}", problem=str(exc))) from exc


def _done(
    folder: Path, *args: str, extra: Optional[Dict[str, str]] = None, data: Optional[str] = None
) -> str:
    """Git's output; when Git fails, its own words as the error."""
    result = _git(folder, *args, extra=extra, data=data)
    if result.returncode:
        raise WorktreeError(result.stderr.strip() or t("Git failed"))
    return result.stdout.strip()


def _repository(cwd: Path) -> Path:
    result = _git(cwd, "rev-parse", "--show-toplevel")
    if result.returncode or not result.stdout.strip():
        raise WorktreeError(t("This folder is not inside a Git repository"))
    return Path(result.stdout.strip()).resolve()


def _home(root: Path) -> Path:
    """The folder of this repository's worktrees, which differs for every repository."""
    common = Path(_done(root, "rev-parse", "--git-common-dir"))
    if not common.is_absolute():
        common = root / common
    key = hashlib.sha256(str(common.resolve()).encode("utf-8")).hexdigest()[:16]
    return data_root() / key


def _entries(root: Path) -> List[_Entry]:
    found: List[_Entry] = []
    path, branch = None, ""
    for line in [*_done(root, "worktree", "list", "--porcelain").splitlines(), ""]:
        if line.startswith("worktree "):
            path = Path(line[len("worktree ") :])
        elif line.startswith("branch "):
            branch = line[len("branch ") :].removeprefix("refs/heads/")
        elif not line and path is not None:
            found.append(_Entry(path.resolve(), branch))
            path, branch = None, ""
    return found


def _base_file(path: Path) -> Path:
    return path.parent / f"{path.name}.base"


def _dirty(folder: Path) -> str:
    # Ignored files count too: they may be a build, or a local secret that nobody copied.
    lines = _done(folder, "status", "--porcelain", "--ignored=matching").splitlines()
    return "\n".join(
        line
        for line in lines
        if not (line.startswith("!! ") and Path(line[3:].strip('"')).name in CACHES)
    )


def start(cwd: Path, name: str = "", tell: Callable[[str], None] = lambda _line: None) -> Session:
    """Find or make the worktree of a name, and say where the console starts.

    A new one sets itself up first; ``tell`` hears of each command before it runs.
    """
    if name:
        check_name(name)
    root = _repository(cwd)
    home = _home(root)
    entries = _entries(root)
    main = entries[0].path
    if not name:
        name = generated_name()
        while any(entry.path.name == name for entry in entries) or (home / name).exists():
            name = generated_name()
        check_name(name)
    branch = f"{BRANCH_PREFIX}{name}"
    path = (home / name).resolve()
    folder = _folder_inside(cwd, root, path)
    for entry in entries:
        if entry.path == path and not path.exists():
            # Someone deleted the folder. Git still counts it; the branch has the work.
            _done(root, "worktree", "remove", str(path))
            continue
        if entry.path == path:
            if entry.branch != branch:
                raise WorktreeError(
                    t("The folder {folder} is a worktree of another branch", folder=str(path))
                )
            base = _base_of(path)
            return Session(name, branch, path, folder, main, base)
        if entry.branch == branch:
            raise WorktreeError(
                t(
                    "Branch {branch} is checked out in {folder}",
                    branch=branch,
                    folder=str(entry.path),
                )
            )
    if path.exists():
        raise WorktreeError(
            t("The folder {folder} exists and is not a worktree of this project", folder=str(path))
        )
    head = _head(root)
    existing = _git(root, "rev-parse", "-q", "--verify", f"refs/heads/{branch}")
    base = head
    if existing.returncode == 0:
        # Not the tip: commits it already has are work that finish() must not throw away.
        base = _git(root, "merge-base", head, existing.stdout.strip()).stdout.strip()
    home.mkdir(parents=True, exist_ok=True)
    _base_file(path).write_text(base + "\n", encoding="utf-8")
    if existing.returncode == 0:
        _done(root, "worktree", "add", "-q", str(path), branch)
    else:
        _done(root, "worktree", "add", "-q", "-b", branch, str(path), base)
    notes = _set_up(main, path, home, name, tell)
    return Session(name, branch, path, _folder_inside(cwd, root, path), main, base, tuple(notes))


def _set_up(
    main: Path, path: Path, home: Path, name: str, tell: Callable[[str], None]
) -> List[str]:
    """Copy the files and run the setup of a new copy; return what happened.

    A failure is one of the lines, and the copy is still given: the work goes on without the setup.
    """
    try:
        lines = setup_copy.prepare(main, path, home / f"{name}.setup.log", tell)
    except Exception as exc:  # Any failure of the setup stays in the note, never in the copy.
        lines = [t("setup: {problem}", problem=" ".join(str(exc).split()))]
    return lines


def _folder_inside(cwd: Path, root: Path, path: Path) -> Path:
    """The same folder inside the worktree, when the console was started in a subfolder."""
    try:
        inside = cwd.resolve().relative_to(root)
    except ValueError:
        return path
    return path / inside if (path / inside).is_dir() else path


def _head(root: Path) -> str:
    if _git(root, "symbolic-ref", "-q", "HEAD").returncode:
        raise WorktreeError(t("HEAD is detached: check out a branch first"))
    commit = _git(root, "rev-parse", "--verify", "-q", "HEAD^{commit}")
    if commit.returncode:
        raise WorktreeError(
            t("This project has no commit yet: make the first commit, then start a worktree")
        )
    return commit.stdout.strip()


def _base_of(path: Path) -> str:
    try:
        return _base_file(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def finish(session: Session) -> Outcome:
    """Remove the worktree when nothing changed and nothing was committed; keep it otherwise."""
    if not session.path.is_dir():
        return Outcome(False, (t("its folder is gone"),))
    reasons = []
    if _dirty(session.path):
        reasons.append(t("uncommitted or ignored files"))
    if not session.base:
        reasons.append(t("a starting commit that is not known"))
    elif _done(session.path, "rev-parse", "HEAD") != session.base:
        reasons.append(t("commits on its branch"))
    if reasons:
        return Outcome(False, tuple(reasons))
    _remove(session.main, session.path, session.branch, _done(session.path, "rev-parse", "HEAD"))
    return Outcome(True)


def _remove(main: Path, path: Path, branch: str, tip: str) -> None:
    # Git refuses to remove a folder with changes: no --force here, and the branch goes only
    # when it still points where it did (update-ref checks the old value).
    _done(main, "worktree", "remove", str(path))
    _done(main, "update-ref", "-d", f"refs/heads/{branch}", tip)
    _base_file(path).unlink(missing_ok=True)


def _owned(root: Path, name: str) -> _Entry:
    """The worktree Anka made for this name: checked by its folder and by its branch."""
    check_name(name)
    path = (_home(root) / name).resolve()
    for entry in _entries(root):
        if entry.path == path and entry.branch == f"{BRANCH_PREFIX}{name}":
            return entry
    raise WorktreeError(t("No worktree named {name} was made by Anka here", name=name))


def remove(cwd: Path, name: str, confirm: Callable[[str], bool]) -> bool:
    """Remove a worktree that has nothing uncommitted and nothing unmerged; ask first."""
    root = _repository(cwd)
    entry = _owned(root, name)
    main = _entries(root)[0].path
    if entry.path.is_dir() and _dirty(entry.path):
        raise WorktreeError(
            t("{name} has uncommitted or ignored files; commit or remove them first", name=name)
        )
    tip = _done(root, "rev-parse", f"refs/heads/{entry.branch}")
    if _git(main, "merge-base", "--is-ancestor", tip, "HEAD").returncode:
        raise WorktreeError(
            t("{name} has commits that are not merged into the main folder yet", name=name)
        )
    if not confirm(name):
        return False
    _remove(main, entry.path, entry.branch, tip)
    return True


def listing(cwd: Path) -> List[Tuple[str, str, Path, bool]]:
    """Name, branch, folder and whether it has changes, for each worktree Anka made here."""
    root = _repository(cwd)
    home = _home(root).resolve()
    found = []
    for entry in _entries(root):
        if entry.path.parent == home and entry.branch == f"{BRANCH_PREFIX}{entry.path.name}":
            changed = entry.path.is_dir() and bool(_dirty(entry.path))
            found.append((entry.path.name, entry.branch, entry.path, changed))
    return found
