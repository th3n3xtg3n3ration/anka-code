# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Workspace path rules shared by every component that reads or writes files."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

# Compared case-insensitively and at any depth: macOS and Windows treat ".GIT"
# as ".git", and a nested repository's hooks are as dangerous as the root's.
PROTECTED_NAMES = frozenset({".git", ".anka", ".anka.yaml"})
# The folder of the sign-in sessions, under the config folder; it holds site cookies, so it is never shared.
SIGN_IN_FOLDER = "sign-ins"


def config_root() -> Path:
    """Return the global Anka state directory."""
    configured = os.environ.get("ANKA_CONFIG_DIR")
    return Path(configured).expanduser() if configured else Path.home() / ".anka"


def is_protected(path: Path) -> bool:
    """Return True when any component names Anka or Git control data."""
    # Windows leaves out dots and spaces at the end of a name.
    return any(part.casefold().rstrip(" .") in PROTECTED_NAMES for part in path.parts)


def stays_inside(root: Path, path: Path) -> bool:
    """Whether a file of the project is one, and not a link that a stranger points elsewhere."""
    resolved_root = root.resolve()
    return resolved_root in path.resolve().parents


def resolve_workspace_path(root: Path, relative_path: str, kept_test: bool = False) -> Path:
    """Resolve a model-supplied path, rejecting escapes and protected files.

    ``kept_test`` allows one protected place: a kept page test, .anka/plays/NAME.json. It is set
    only by the page tool that the user approved, and by undo of that change.
    """
    value = str(relative_path)
    # As it is: "notes.txt " with a space at the end is another file than "notes.txt".
    path = Path(value)
    if not value.strip() or path.is_absolute() or ".." in path.parts:
        raise RuntimeError(f"Unsafe patch path: {relative_path!r}")
    if is_protected(path) and not (kept_test and _kept_test(path)):
        raise RuntimeError(f"Protected patch path: {relative_path!r}")

    resolved_root = root.resolve()
    target = (resolved_root / path).resolve(strict=False)
    try:
        resolved_relative = target.relative_to(resolved_root)
    except ValueError as exc:
        raise RuntimeError(f"Patch path escapes workspace: {relative_path!r}") from exc
    if is_protected(resolved_relative) and not (kept_test and _kept_test(resolved_relative)):
        raise RuntimeError(f"Protected patch path: {relative_path!r}")
    return target


def _kept_test(path: Path) -> bool:
    return len(path.parts) == 3 and path.parts[:2] == (".anka", "plays") and path.suffix == ".json"


def atomic_write(target: Path, data: bytes) -> None:
    """Replace a file so that readers see the old or the new content, never a mix."""
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.anka-", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def remove_tree(folder: Path) -> None:
    """Remove a folder of Anka's own with all it holds; what cannot go is left, without an error.

    Windows removes no read-only file, and Git writes its objects read-only: such a file is
    opened and tried once more."""

    def unlocked(remove: Any, path: str, _error: Any) -> None:
        try:
            os.chmod(path, 0o700)
            remove(path)
        except OSError:
            pass

    shutil.rmtree(folder, onerror=unlocked)
