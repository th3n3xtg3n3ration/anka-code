# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A private copy of a project, and what became different in it."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from anka.execution.changes import FileChange
from anka.execution.checkpoint import sha256
from anka.execution.process import GIT, WINDOWS, link_folder
from anka.workspace import resolve_workspace_path

MAX_COPY_BYTES = 500 * 1024 * 1024
MAX_CHANGED_BYTES = 50 * 1024 * 1024
# Dependency directories are linked, not copied; the sandbox keeps them read-only.
LINKED_DIRECTORIES = ("node_modules", ".venv", "venv")
# Tools write these next to the packages. Vitest does not even start if it cannot.
CACHES = {".cache", ".vite", ".vite-temp"}
IGNORED_DIRECTORIES = {
    ".git",
    ".anka",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    *LINKED_DIRECTORIES,
}


def workspace_files(root: Path, with_env: bool = False, strict: bool = False) -> List[Path]:
    """List files, leaving out whatever Git ignores (such as .env).

    With ``strict``, a repository that Git cannot read is an error.
    """
    try:
        listing = subprocess.run(
            [*GIT, "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=root,
            capture_output=True,
            timeout=30,
            check=False,
        )
        if listing.returncode == 0:
            return [Path(os.fsdecode(raw)) for raw in listing.stdout.split(b"\0") if raw]
        problem = " ".join(os.fsdecode(listing.stderr).split())[-300:]
    except subprocess.SubprocessError as exc:
        problem = str(exc)
    except OSError:
        problem = ""  # Without Git, nobody can tell.
    places = [folder / ".git" for folder in (root, *root.parents)] if strict and problem else []
    if any(place.is_file() or (place / "HEAD").is_file() for place in places):
        # Its ignored files, often secrets, would go along unnoticed.
        raise RuntimeError(f"Git cannot list the project's files: {problem}")
    files: List[Path] = []
    for folder, directories, names in os.walk(root):
        directories[:] = [name for name in directories if name not in IGNORED_DIRECTORIES]
        files.extend(
            (Path(folder) / name).relative_to(root)
            for name in names
            if with_env or not name.startswith(".env")
        )
    return files


def copy_workspace(
    source_root: Path, destination: Path, cancelled: Optional[threading.Event] = None
) -> Dict[str, str]:
    """Copy a project's files; return the hash of each one."""
    hashes: Dict[str, str] = {}
    copied = 0
    for relative in workspace_files(source_root, strict=True):
        if cancelled is not None and cancelled.is_set():
            raise RuntimeError("copying was cancelled")
        source = source_root / relative
        # A link could point at private files outside the workspace.
        if source.is_symlink() or not source.is_file():
            continue
        copied += source.stat().st_size
        if copied > MAX_COPY_BYTES:
            raise RuntimeError("workspace is larger than 500 MB")
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        # The hash must describe exactly what was copied, even if someone is typing.
        data = source.read_bytes()
        target.write_bytes(data)
        shutil.copystat(source, target)
        hashes[relative.as_posix()] = sha256(data)
    return hashes


def link_dependencies(source_root: Path, destination: Path) -> None:
    """Make installed packages available without copying them."""
    for name in LINKED_DIRECTORIES:
        source = source_root / name
        if not source.is_dir() or (destination / name).exists():
            continue
        if name != "node_modules" or WINDOWS:
            link_folder(destination / name, source.resolve())
            continue
        # A folder of its own with a link to each package, so that caches can be written to it.
        (destination / name).mkdir()
        for package in source.resolve().iterdir():
            if package.name not in CACHES:
                (destination / name / package.name).symlink_to(package)


class WorkspaceCopy:
    """Let a task work on files without touching the project."""

    def __init__(self, source_root: Path, directory: Path) -> None:
        self.source_root = source_root.resolve()
        # The same folder name, since models mention it.
        self.root = directory.resolve() / (self.source_root.name or "project")
        self.root.mkdir(parents=True)
        self.base = copy_workspace(self.source_root, self.root)
        if _is_git_project(self.source_root):
            self._start_history()
        link_dependencies(self.source_root, self.root)

    @classmethod
    def reopen(cls, source_root: Path, directory: Path, base: Dict[str, str]) -> "WorkspaceCopy":
        """The copy of an earlier attempt as it was left, with the hashes it started from."""
        copy = cls.__new__(cls)
        copy.source_root = source_root.resolve()
        copy.root = directory.resolve() / (copy.source_root.name or "project")
        if not copy.root.is_dir():
            raise RuntimeError("the kept copy is gone")
        copy.base = dict(base)
        return copy

    def take_up(self) -> Tuple[List[str], List[str]]:
        """Take the project's changes made since the copy started; return (taken, conflicts).

        A file that only the project changed is copied in. A file that the task changed too is a
        conflict and is left alone: nothing is overwritten."""
        taken: List[str] = []
        conflicts: List[str] = []
        # Files the user added: the same choice as the first copy made (ignore rules, no secrets).
        added = {path.as_posix() for path in workspace_files(self.source_root)}
        for relative in sorted(added - set(self.base)):
            source = resolve_workspace_path(self.source_root, relative)
            if source.is_symlink() or not source.is_file():
                continue
            data = source.read_bytes()
            place = resolve_workspace_path(self.root, relative)
            if place.exists() or place.is_symlink():
                if place.is_file() and not place.is_symlink() and place.read_bytes() == data:
                    self.base[relative] = sha256(data)
                else:
                    conflicts.append(relative)
                continue
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_bytes(data)
            self.base[relative] = sha256(data)
            taken.append(relative)
        for relative in sorted(self.base):
            source = resolve_workspace_path(self.source_root, relative)
            current = source.read_bytes() if source.is_file() else None
            now = sha256(current) if current is not None else None
            if now == self.base[relative]:
                continue
            place = resolve_workspace_path(self.root, relative)
            mine = place.read_bytes() if place.is_file() else None
            if (sha256(mine) if mine is not None else None) != self.base[relative]:
                conflicts.append(relative)
                continue
            if current is None:
                place.unlink(missing_ok=True)
                del self.base[relative]
            else:
                place.parent.mkdir(parents=True, exist_ok=True)
                place.write_bytes(current)
                self.base[relative] = now
            taken.append(relative)
        return taken, conflicts

    def admit(self, relative: str, before: Optional[bytes], after: Optional[bytes]) -> None:
        """Let the copy know a file that Git ignores, because an earlier task worked on it.

        Whether that change was applied is seen by what the file holds.
        """
        target = resolve_workspace_path(self.source_root, relative)
        if relative in self.base or not target.is_file():
            return
        content = target.read_bytes()
        if content not in (before, after):
            raise RuntimeError(
                f"{relative} was changed since the last task, so it cannot be continued"
            )
        place = resolve_workspace_path(self.root, relative)
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_bytes(content)
        self.base[relative] = sha256(content)

    def _start_history(self) -> None:
        """Give the copy its own repository, so ignore rules and diffs work in it."""
        # Variables such as GIT_DIR would redirect these commands to the project itself.
        env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        git = ["git", "-c", "user.name=Anka", "-c", "user.email=anka@localhost"]
        git += ["-c", "core.hooksPath=/dev/null", "-c", "core.looseCompression=0"]
        try:
            for arguments in (
                ["init", "-q", "--template="],
                ["add", "--force", "--all"],
                ["commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "The project so far"],
            ):
                subprocess.run(
                    [*git, *arguments],
                    cwd=self.root,
                    env=env,
                    capture_output=True,
                    timeout=120,
                    check=True,
                )
            exclude = self.root / ".git" / "info" / "exclude"
            exclude.parent.mkdir(exist_ok=True)
            exclude.write_text("".join(f"/{name}\n" for name in LINKED_DIRECTORIES))
        except (OSError, subprocess.SubprocessError):
            shutil.rmtree(self.root / ".git", ignore_errors=True)

    def changes(self, written: Iterable[str] = ()) -> List[FileChange]:
        """Compare the copy with what was copied.

        ``written`` names files the task wrote on purpose: they count even
        when Git ignores them, unlike the leftovers of a build.
        """
        found = {path.as_posix() for path in workspace_files(self.root, with_env=True)}
        result: List[FileChange] = []
        size = 0
        for relative in sorted({*self.base, *found, *written}):
            path = self.root / relative
            if path.is_symlink() or (path.exists() and not path.is_file()):
                if relative in self.base:
                    raise RuntimeError(f"{relative} was replaced by something else than a file")
                continue
            after = path.read_bytes() if path.is_file() else None
            known = self.base.get(relative)
            if (sha256(after) if after is not None else None) == known:
                continue
            size += len(after or b"")
            if size > MAX_CHANGED_BYTES:
                raise RuntimeError("The task changed more than 50 MB of files")
            executable = after is not None and path.stat().st_mode & 0o100
            result.append(
                FileChange(
                    relative, self._original(relative), after, 0o755 if executable else 0o644
                )
            )
        return result

    def _original(self, relative: str) -> Optional[bytes]:
        """Read the project's own version, which must still be the one copied."""
        target = resolve_workspace_path(self.source_root, relative)
        current = target.read_bytes() if target.is_file() else None
        known = self.base.get(relative)
        if (sha256(current) if current is not None else None) == known:
            return current
        if known is None and _was_hidden(self.source_root, relative):
            raise RuntimeError(f"{relative} already exists, but the task was not allowed to see it")
        raise RuntimeError(f"{relative} changed while the task was running")


def _git_succeeds(root: Path, *arguments: str) -> bool:
    try:
        result = subprocess.run(
            [*GIT, *arguments], cwd=root, capture_output=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _is_git_project(root: Path) -> bool:
    return _git_succeeds(root, "rev-parse", "--is-inside-work-tree")


def _was_hidden(root: Path, relative: str) -> bool:
    path = root / relative
    return (
        path.is_symlink()
        or path.name.startswith(".env")
        or _git_succeeds(root, "check-ignore", "-q", "--", relative)
    )
