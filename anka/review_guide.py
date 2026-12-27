# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Reading order for a review: changed files in the order a reader can follow them.

A Python file comes after the changed files it imports, so a definition is read before its
use. Other files keep their path order and come after the Python files. What the reader has
seen is kept in the git directory of the project, never in the project's files, and a file
counts as seen only while its content is the same as when it was marked.
"""

from __future__ import annotations

import ast
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from anka.github import GitHubError, _run

SEEN_FILE = "anka-review-seen.json"


def _module_names(path: str) -> List[str]:
    """Dotted names a Python file can be imported as, e.g. pkg/mod.py -> pkg.mod, pkg."""
    parts = path[: -len(".py")].split("/")
    names = [".".join(parts)]
    if parts[-1] == "__init__":
        names.append(".".join(parts[:-1]))
    return [name for name in names if name]


def _imports(text: str) -> List[str]:
    """Every module a file imports, with its parents: a.b.c also names a and a.b."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []  # A broken file has no readable imports; it is ordered by its path.
    found: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.append(node.module)
            found.extend(f"{node.module}.{alias.name}" for alias in node.names)
    result: List[str] = []
    for name in found:
        pieces = name.split(".")
        result.extend(".".join(pieces[:size]) for size in range(1, len(pieces) + 1))
    return result


def reading_order(files: Dict[str, str]) -> List[str]:
    """The paths in reading order. Cycles are broken by path, so every file comes out once."""
    python = sorted(path for path in files if path.endswith(".py"))
    owner: Dict[str, str] = {}
    for path in python:
        for name in _module_names(path):
            owner.setdefault(name, path)

    needs: Dict[str, List[str]] = {}
    for path in python:
        deps = {owner[name] for name in _imports(files[path]) if name in owner}
        deps.discard(path)
        needs[path] = sorted(deps)

    order: List[str] = []
    done: set = set()

    def visit(path: str, active: set) -> None:
        # A file in the middle of being visited is part of a cycle; it is not waited for again.
        if path in done or path in active:
            return
        active.add(path)
        for dep in needs[path]:
            visit(dep, active)
        active.discard(path)
        done.add(path)
        order.append(path)

    for path in python:
        visit(path, set())
    order.extend(sorted(path for path in files if not path.endswith(".py")))
    return order


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _seen_path(root: Path) -> Optional[Path]:
    """The file in the git directory; none when the project is not a git repository."""
    try:
        git_dir = Path(_run(["git", "rev-parse", "--absolute-git-dir"], root).strip())
    except GitHubError:  # Not a repository, or git is missing: nothing to remember in.
        return None
    return git_dir / SEEN_FILE if git_dir.is_dir() else None


def load_seen(root: Path) -> Dict[str, str]:
    """Path -> digest of the content the reader has seen. A broken or missing file is empty."""
    path = _seen_path(root)
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(value) for key, value in data.items()}


def mark_seen(root: Path, texts: Dict[str, str]) -> None:
    """Remember the given files as seen. The file is replaced in one piece, never half written."""
    path = _seen_path(root)
    if path is None:
        return
    seen = load_seen(root)
    seen.update({name: _digest(text) for name, text in texts.items()})
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(seen, indent=2, sort_keys=True), encoding="utf-8")
    temp.replace(path)


def is_seen(seen: Dict[str, str], path: str, text: str) -> bool:
    return seen.get(path) == _digest(text)


def changed_texts(root: Path, base: str, head: str = "HEAD") -> Dict[str, str]:
    """The content of each file the change touches, as it is at head; deleted files are left out."""
    try:
        _run(["git", "rev-parse", "--is-inside-work-tree"], root)
    except GitHubError as exc:
        raise GitHubError("This folder is not a git repository") from exc
    names = _run(["git", "diff", "--name-only", "--no-renames", f"{base}...{head}"], root)
    texts: Dict[str, str] = {}
    for name in names.splitlines():
        if not name.strip():
            continue
        try:
            # Not stripped: the same bytes are hashed when marked and when checked again.
            shown = subprocess.run(
                ["git", "show", f"{head}:{name}"], cwd=root, capture_output=True, timeout=60.0
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if shown.returncode == 0:
            texts[name] = shown.stdout.decode("utf-8", errors="replace")
    return texts


def guide(root: Path, base: Optional[str] = None) -> List[tuple]:
    """(path, seen) for each changed file, in reading order, against the given or default base."""
    from anka.review_pr import _default_branch

    texts = changed_texts(root, base or _default_branch(root))
    seen = load_seen(root)
    return [(path, is_seen(seen, path, texts[path])) for path in reading_order(texts)]
