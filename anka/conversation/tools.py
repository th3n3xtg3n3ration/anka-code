# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Read-only project tools that chat models can call.

The protocol is plain text so that it works with every provider and with local
models that have no native tool calling: a reply that starts with ``TOOL`` and
a JSON object is a request, anything else is the answer.
"""

from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set

from anka.execution.workspace_copy import IGNORED_DIRECTORIES
from anka.private_files import is_private, pathspecs, patterns_for
from anka.tools.builtin.git import GitTool
from anka.workspace import resolve_workspace_path
from anka.workspace_index import MAX_INDEXED_FILES, WorkspaceIndex

MAX_RESULT_CHARS = 12_000
MAX_READ_LINES = 400
MAX_FILE_BYTES = 1_000_000
# Someone may start Anka in their home folder.
MAX_SECRET_FOLDERS = 20_000
MAX_SECRET_FILES = 1_000
# Installed packages, whatever the folder is called; HTTP libraries read their *.pem files.
ENVIRONMENT_MARKS = {"pyvenv.cfg", "conda-meta"}
SENSITIVE_NAMES = re.compile(
    r"^\.env(?!\.example)|\.(?:pem|key|p12|pfx)$|^id_(?:rsa|dsa|ecdsa|ed25519)|^credentials\.json$",
    re.IGNORECASE,
)
SENSITIVE_PATHSPECS = [
    f":(exclude,icase,glob)**/{name}"
    for name in (".env*", "*.pem", "*.key", "*.p12", "*.pfx", "id_*", "credentials.json")
]
TOOL_CALL = re.compile(r"^\s*(?:```\w*\s*)?TOOL\s*:?\s*(?=\{)")


def secret_files(*roots: Path, private: Optional[Sequence[str]] = None) -> List[Path]:
    """Return the files of projects that commands must not read, in whatever folder.

    ``private`` are the user's ``private_files`` globs; by default those of all the projects.
    """
    found, visited = set(), 0
    own: Set[Path] = set()  # Named in the settings; a folder counts as a whole.
    globs = (
        list(private)
        if private is not None
        else [glob for root in roots for glob in patterns_for(root)]
    )
    for root in roots:
        places = [*root.glob("*"), *root.glob("[!.]*/*")]  # Also behind links to folders.
        found.update(path for path in places if SENSITIVE_NAMES.search(path.name))
        level = [root]
        while level and visited < MAX_SECRET_FOLDERS:
            deeper: List[Path] = []
            for folder in level:
                visited += 1
                try:
                    with os.scandir(folder) as listing:
                        entries = list(listing)
                except OSError:
                    continue
                if folder != root and any(entry.name in ENVIRONMENT_MARKS for entry in entries):
                    continue
                for entry in entries:
                    if SENSITIVE_NAMES.search(entry.name):
                        found.add(folder / entry.name)
                    elif is_private(_under(folder / entry.name, root), globs):
                        own.add(folder / entry.name)
                    elif entry.is_dir(follow_symlinks=False):
                        if entry.name not in IGNORED_DIRECTORIES:
                            deeper.append(folder / entry.name)
            level = deeper
    # A command line has a limit. Passwords are in .env files more often than elsewhere.
    files = sorted(found, key=lambda path: (not path.name.startswith(".env"), len(path.parts)))
    if os.name == "nt":  # There the rights are taken from each file.
        own = {
            Path(folder) / name
            for path in own
            for folder, _folders, names in (
                os.walk(path) if path.is_dir() else [(path.parent, [], [path.name])]
            )
            for name in names
        }
    room = MAX_SECRET_FILES - len(own)
    if room < 0 or visited >= MAX_SECRET_FOLDERS and globs:
        raise RuntimeError(
            "there are more private files than the sandbox can hide, so no command runs; name "
            "their folder in private_files instead"
        )
    return [*sorted(own), *[path for path in files if path.is_file()][:room]]


def _under(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


class ToolError(ValueError):
    """A problem the model can correct, returned to it as the tool result."""


class WorkspaceTools:
    """Read, search, and inspect one workspace without changing it."""

    DESCRIPTIONS = {
        "list_files": ('{"pattern": "*.py"}', "List project files, optionally filtered by a glob"),
        "read_file": ('{"path": "src/app.py", "start": 1}', "Read a file from a line number"),
        "search": ('{"text": "def main", "pattern": "*.py"}', "Find text in project files"),
        "git_status": ("{}", "Show uncommitted files"),
        "git_diff": ('{"path": "src/app.py"}', "Show uncommitted changes"),
        "git_log": ("{}", "Show recent commits"),
    }

    def __init__(self, root_path: Path, private_files: Optional[Sequence[str]] = None) -> None:
        self.root_path = root_path.resolve()
        # The user's private_files globs; the project's own are added through the settings.
        self.private = list(
            patterns_for(self.root_path) if private_files is None else private_files
        )
        self.index = WorkspaceIndex(self.root_path)
        self.git = GitTool(root_path=self.root_path)
        self._handlers: Dict[str, Callable[[Dict[str, Any]], Any]] = {
            "list_files": self._list_files,
            "read_file": self._read_file,
            "search": self._search,
        }

    def mentioned_files(self, prompt: str, limit: int = 3) -> List[str]:
        """Return project files the user named, with or without a leading @."""
        words = {word.strip("@`'\"()[]{}.,;:!?") for word in prompt.split()}
        # Turkish attaches case suffixes with an apostrophe: "slug.py'yi oku".
        words |= {re.split(r"['’]", word)[0] for word in words}
        return [
            path
            for path in self._files()
            if path in words or ("." in Path(path).name and Path(path).name in words)
        ][:limit]

    async def run(self, name: str, args: Dict[str, Any]) -> str:
        """Execute one call; failures become text the model can react to."""
        try:
            if name.startswith("git_") and name in self.DESCRIPTIONS:
                output = await self._run_git(name, args)
            elif name in self._handlers:
                output = self._handlers[name](args)
            else:
                raise ToolError(f"Unknown tool. Available: {', '.join(self.DESCRIPTIONS)}")
        except (ToolError, RuntimeError, OSError) as exc:
            return f"Error: {exc}"
        if len(output) > MAX_RESULT_CHARS:
            return output[:MAX_RESULT_CHARS] + "\n[truncated]"
        return output or "(empty)"

    def _files(self, pattern: Any = None) -> List[str]:
        files = [
            path
            for path in self.index.list_files(limit=MAX_INDEXED_FILES)
            if not self._is_sensitive(path)
        ]
        if pattern:
            # "**/" stands for any number of folders, also for none.
            values = {str(pattern), str(pattern).replace("**/", "")}
            files = [
                path
                for path in files
                if any(
                    fnmatch.fnmatch(path, value) or fnmatch.fnmatch(Path(path).name, value)
                    for value in values
                )
            ]
        return files

    def _is_sensitive(self, path: str) -> bool:
        if SENSITIVE_NAMES.search(os.path.basename(path.rstrip("/"))) is not None:
            return True
        return is_private(path, self.private)

    def _excludes(self) -> List[str]:
        """Git pathspecs that keep secrets and private files out of diffs and listings."""
        return [*SENSITIVE_PATHSPECS, *pathspecs(self.private)]

    def _list_files(self, args: Dict[str, Any]) -> str:
        return "\n".join(self._files(args.get("pattern")))

    def _read_file(self, args: Dict[str, Any]) -> str:
        requested = str(args.get("path", ""))
        target = resolve_workspace_path(self.root_path, requested)
        relative = target.relative_to(self.root_path).as_posix()
        # Only indexed files: Git-ignored ones are where projects keep secrets.
        if relative not in self._files():
            raise ToolError(f"{requested} is not a readable project file")
        lines = self._read_text(target).splitlines()
        try:
            start = max(1, int(args.get("start", 1)))
        except (TypeError, ValueError) as exc:
            raise ToolError("start must be a line number") from exc
        selected = lines[start - 1 : start - 1 + MAX_READ_LINES]
        body = "\n".join(f"{number}: {line}" for number, line in enumerate(selected, start))
        remaining = len(lines) - (start - 1 + len(selected))
        return body + (f"\n[{remaining} more lines]" if remaining > 0 else "")

    def _search(self, args: Dict[str, Any]) -> str:
        needle = str(args.get("text", "")).casefold()
        if not needle.strip():
            raise ToolError("text must not be empty")
        matches: List[str] = []
        for relative in self._files(args.get("pattern")):
            target = self.root_path / relative
            try:
                # Skips links, which may lead out of the workspace.
                if target.is_symlink():
                    continue
                text = self._read_text(target)
            except (ToolError, OSError):
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                if needle in line.casefold():
                    matches.append(f"{relative}:{number}: {line.strip()[:200]}")
                    if len(matches) >= 100:
                        return "\n".join(matches) + "\n[more matches omitted]"
        return "\n".join(matches) or "No matches"

    @staticmethod
    def _read_text(target: Path) -> str:
        if target.stat().st_size > MAX_FILE_BYTES:
            raise ToolError("File is too large")
        try:
            return target.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise ToolError("Not a text file") from exc

    async def _run_git(self, name: str, args: Dict[str, Any]) -> str:
        if name == "git_status":
            result = await self.git.execute(subcommand="status", args="--short --branch")
        elif name == "git_log":
            result = await self.git.execute(subcommand="log", args="--oneline -20")
        else:
            paths = self._files()
            if args.get("path"):
                paths = [path for path in paths if path == str(args["path"])]
                if not paths:
                    raise ToolError(f"{args['path']} is not a readable project file")
                result = await self.git.run("diff", ["HEAD", "--", *paths])
            else:
                result = await self.git.run("diff", ["HEAD", "--", ".", *self._excludes()])
        if not result.success:
            raise ToolError((result.error or "git failed").strip())
        return result.output
