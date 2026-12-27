# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Reading order for a review: changed files in the order a reader can follow them.

A file comes after the changed files it imports, so a definition is read before its use. Python
imports are read from the code (relative ones too, inside a package); JavaScript and TypeScript
count only relative imports such as "./lib", with the usual extensions and index files. Other
files keep their path order and come after the code files. What the reader has seen is kept in
the git directory of the project, never in the project's files, and a file counts as seen only
while its content is the same as when it was marked.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Set

from anka.execution.filelock import exclusive
from anka.github import GitHubError, _run

SEEN_FILE = "anka-review-seen.json"
LOCK_FILE = "anka-review-seen.lock"
SCRIPT_SUFFIXES = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
# A relative specifier, after import, from, export ... from, or require.
JS_IMPORT = re.compile(r"\b(?:import|from|require)\s*\(?\s*['\"](\.{1,2}/[^'\"\n]+)['\"]")


def _module_names(path: str) -> List[str]:
    """Dotted names a Python file can be imported as, e.g. pkg/mod.py -> pkg.mod, pkg."""
    parts = path[: -len(".py")].split("/")
    names = [".".join(parts)]
    if parts[-1] == "__init__":
        names.append(".".join(parts[:-1]))
    return [name for name in names if name]


def _with_parents(name: str) -> List[str]:
    """a.b.c also names a and a.b: importing a submodule runs its parents first."""
    pieces = name.split(".")
    return [".".join(pieces[:size]) for size in range(1, len(pieces) + 1)]


def _python_imports(path: str, text: str) -> List[str]:
    """Every dotted module a file imports, relative imports resolved against its package."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []  # A broken file has no readable imports; it is ordered by its path.
    package = path.split("/")[:-1]
    found: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
            continue
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.level:
            # One dot is this package; each more dot goes one level up. Too many: not ours.
            if node.level - 1 > len(package):
                continue
            base = package[: len(package) - (node.level - 1)]
        else:
            base = []
        module = base + (node.module.split(".") if node.module else [])
        if module:
            found.append(".".join(module))
        found.extend(".".join(module + [alias.name]) for alias in node.names)
    result: List[str] = []
    for name in found:
        result.extend(_with_parents(name))
    return result


def _normal(path: str) -> str:
    """Joins and removes . and .. from a repository path, always with forward slashes."""
    return os.path.normpath(path).replace(os.sep, "/")


def _js_imports(path: str, text: str, names: Set[str]) -> Set[str]:
    """Changed files a JavaScript or TypeScript file imports with a relative specifier."""
    folder = os.path.dirname(path)
    found: Set[str] = set()
    for spec in JS_IMPORT.findall(text):
        target = _normal(os.path.join(folder, spec))
        candidates = [target]
        if not target.endswith(SCRIPT_SUFFIXES):
            candidates += [target + suffix for suffix in SCRIPT_SUFFIXES]
            candidates += [f"{target}/index{suffix}" for suffix in SCRIPT_SUFFIXES]
        for candidate in candidates:
            if candidate in names:
                found.add(candidate)
                break
    found.discard(path)
    return found


def reading_order(files: Dict[str, str]) -> List[str]:
    """The paths in reading order. Cycles are broken by path, so every file comes out once."""
    python = sorted(path for path in files if path.endswith(".py"))
    scripts = sorted(path for path in files if path.endswith(SCRIPT_SUFFIXES))
    owner: Dict[str, str] = {}
    for path in python:
        for name in _module_names(path):
            owner.setdefault(name, path)

    needs: Dict[str, List[str]] = {}
    for path in python:
        deps = {owner[name] for name in _python_imports(path, files[path]) if name in owner}
        deps.discard(path)
        needs[path] = sorted(deps)
    script_names = set(scripts)
    for path in scripts:
        needs[path] = sorted(_js_imports(path, files[path], script_names))

    order: List[str] = []
    done: Set[str] = set()

    def visit(path: str, active: Set[str]) -> None:
        # A file in the middle of being visited is part of a cycle; it is not waited for again.
        if path in done or path in active:
            return
        active.add(path)
        for dep in needs[path]:
            visit(dep, active)
        active.discard(path)
        done.add(path)
        order.append(path)

    for path in python + scripts:
        visit(path, set())
    order.extend(sorted(path for path in files if path not in done))
    return order


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _git_file(root: Path, name: str) -> Optional[Path]:
    """A file in the git directory, found by git itself: in a worktree .git is a file, not a folder."""
    try:
        answer = _run(["git", "rev-parse", "--git-path", name], root).strip()
    except GitHubError:  # Not a repository, or git is missing: nothing to remember in.
        return None
    if not answer:
        return None
    path = Path(answer)
    if not path.is_absolute():
        path = Path(root) / path
    return path if path.parent.is_dir() else None


def _seen_path(root: Path) -> Optional[Path]:
    return _git_file(root, SEEN_FILE)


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
    """Remember the given files as seen. Two consoles marking at once keep both: the lock
    covers the read and the write, and the file is replaced in one piece, never half written."""
    path = _seen_path(root)
    if path is None:
        return
    lock = _git_file(root, LOCK_FILE)
    if lock is None:
        return
    with exclusive(lock):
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
    texts = changed_texts(root, base or _default_base(root))
    seen = load_seen(root)
    return [(path, is_seen(seen, path, texts[path])) for path in reading_order(texts)]


def guide_lines(root: Path, words: List[str], base: Optional[str] = None) -> List[str]:
    """The console's answer to /guide: the list, or `mark FILE...` to remember files as seen."""
    if words[:1] == ["mark"]:
        texts = changed_texts(root, base or _default_base(root))
        chosen = {name: texts[name] for name in words[1:] if name in texts}
        mark_seen(root, chosen)
        return [f"Marked as seen: {len(chosen)}"]
    rows = guide(root, base)
    if not rows:
        return ["Nothing changed against the default branch"]
    lines = [f"Reading order: {len(rows)} files"]
    lines += [
        f"{number:>3}. {'Seen' if seen else 'New':<5} {path}"
        for number, (path, seen) in enumerate(rows, 1)
    ]
    return lines


def _default_base(root: Path) -> str:
    """The remote's default branch; without a remote, a local main or master."""
    from anka.review_pr import ReviewError, _default_branch

    try:
        return _default_branch(root)
    except ReviewError:
        for name in ("main", "master"):
            try:
                _run(["git", "rev-parse", "--verify", "--quiet", name], root)
                return name
            except GitHubError:
                continue
        raise
