# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The git work of saving: named files, the index as it is, a digest of what was shown, and the
person's own commit hooks. Shared by a finished task and by the console's /commit and /pr.

Names come from git with -z, so Turkish letters, spaces and quotes arrive as they are. Nothing
here pushes unless asked with ``network=True``, and then no password question can appear: a
prompt that nobody sees would hang the console."""

import hashlib
import os
import subprocess
import tempfile
import threading
import time
from contextvars import ContextVar
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Sequence, Tuple

from anka.cli.language import t
from anka.execution.process import GIT

MESSAGE_CHARS = 72
GIT_SECONDS = 60
NETWORK_SECONDS = 300
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
# Set by the console's worker thread: when it is set, a running git is stopped (Escape).
STOP: ContextVar[Optional[threading.Event]] = ContextVar("anka_git_stop", default=None)


def checked_names(names: Sequence[object]) -> List[str]:
    """File names as git should read them: relative, inside the folder, and no other kind."""
    kept: List[str] = []
    for name in names:
        if not isinstance(name, str) or not name:
            continue
        path = PurePosixPath(name.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(t("The task named a file outside its folder: {name}", name=name))
        kept.append(name)
    return kept


def git(
    root: Path,
    *args: str,
    hooks: bool = False,
    network: bool = False,
    index: Optional[str] = None,
) -> str:
    """Git the way the rest of Anka runs it: its own settings, names taken literally. With hooks,
    the person's own commit checks run. With network, git never asks for a password here."""
    command = ("git",) if hooks else GIT
    env = dict(os.environ)
    if index is not None:
        env["GIT_INDEX_FILE"] = index
    if network:
        env["GIT_TERMINAL_PROMPT"] = "0"
        if "GIT_SSH_COMMAND" not in env and not _own_ssh(root):
            env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    out, err, code = run([*command, "-C", str(root), "--literal-pathspecs", *args], network, env)
    if code != 0:
        reason = (err or out or "").strip().splitlines()
        raise ValueError(_reason(reason, network))
    return out


def _own_ssh(root: Path) -> bool:
    """Whether the person set an SSH command of their own, such as one with another key."""
    try:
        return bool(git(root, "config", "--get", "core.sshCommand").strip())
    except ValueError:
        return False


def run(argv: Sequence[str], network: bool, env: Dict[str, str]) -> Tuple[str, str, int]:
    """Run one program; Escape (STOP) kills it, and it is stopped when it takes too long."""
    seconds = NETWORK_SECONDS if network else GIT_SECONDS
    try:
        proc = subprocess.Popen(
            list(argv),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
    except OSError as exc:
        raise ValueError(t("git could not run: {error}", error=str(exc))) from exc
    stop = STOP.get()
    ends = time.monotonic() + seconds
    while True:
        try:
            out, err = proc.communicate(timeout=0.25)
            break
        except subprocess.TimeoutExpired:
            if (stop is not None and stop.is_set()) or time.monotonic() > ends:
                proc.kill()
                proc.communicate()
                if stop is not None and stop.is_set():
                    raise ValueError(t("Stopped by you")) from None
                raise ValueError(t("git took too long and was stopped")) from None
    return out, err, proc.returncode


def _reason(lines: List[str], network: bool) -> str:
    text = lines[0] if lines else t("git refused the commit")
    if network and any(
        word in " ".join(lines)
        for word in (
            "Authentication",
            "could not read",
            "Permission denied",
            "Invalid username",
            "403",
            "401",
        )
    ):
        return t(
            "GitHub did not accept the sign-in. Sign in once with gh auth login, then type /pr again."
        )
    return text


def toplevel(root: Path) -> Tuple[Path, str]:
    """The top of the repository above this folder, and this folder's place in it ("" or "sub/")."""
    top = git(root, "rev-parse", "--show-toplevel").strip()
    prefix = git(root, "rev-parse", "--show-prefix").strip()
    return Path(top), prefix


def has_head(root: Path) -> bool:
    try:
        git(root, "rev-parse", "--verify", "--quiet", "HEAD")
    except ValueError:
        return False
    return True


def status(root: Path) -> List[Tuple[str, str, str, Optional[str]]]:
    """(index, work, path, old name) for every changed file of the repository, names with -z."""
    parts = git(root, "status", "--porcelain", "-z", "--untracked-files=all").split("\0")
    found: List[Tuple[str, str, str, Optional[str]]] = []
    position = 0
    while position < len(parts):
        entry = parts[position]
        position += 1
        if len(entry) < 4:
            continue
        old = None
        if entry[0] in "RC" and position < len(parts):
            old = parts[position]
            position += 1
        found.append((entry[0], entry[1], entry[3:], old))
    return found


def staged_names(root: Path) -> List[str]:
    """Every file that the index changes against the last commit, both sides of a rename."""
    if not has_head(root):
        return [n for n in git(root, "ls-files", "-z", "--cached").split("\0") if n]
    return [
        n
        for n in git(root, "diff", "--cached", "--name-only", "-z", "--no-renames").split("\0")
        if n
    ]


def numstat(root: Path, names: Sequence[str]) -> Dict[str, Tuple[int, int, bool]]:
    """Added lines, removed lines and whether binary, per file, read with -z so any name works."""
    found: Dict[str, Tuple[int, int, bool]] = {}
    if not names or not has_head(root):
        return found
    text = git(root, "diff", "--numstat", "-z", "--no-renames", "HEAD", "--", *names)
    for entry in text.split("\0"):
        parts = entry.split("\t")
        if len(parts) != 3:
            continue
        added, removed, name = parts
        found[name] = (0, 0, True) if added == "-" else (int(added), int(removed), False)
    return found


def index_tree(root: Path) -> str:
    return git(root, "write-tree").strip()


def shown_tree(root: Path, files: Sequence[str]) -> str:
    """The tree a commit of these files would make, built in a scratch index: the real index stays."""
    with tempfile.TemporaryDirectory(prefix="anka-index-") as folder:
        scratch = str(Path(folder) / "index")
        if has_head(root):
            git(root, "read-tree", "HEAD", index=scratch)
        if files:
            git(root, "add", "-A", "--", *files, index=scratch)
        return git(root, "write-tree", index=scratch).strip()


def tree_digest(tree: str, message: str) -> str:
    return hashlib.sha256(f"{tree}\0{message}".encode("utf-8")).hexdigest()


def save(root: Path, files: Optional[Sequence[str]], message: str, shown: str) -> str:
    """Commit the index as it is, after adding ``files`` when given. Refuses when the index is not
    the tree the person was shown. Returns the short hash of the commit."""
    before = index_tree(root)
    if files is not None:
        git(root, "add", "-A", "--", *files)
    try:
        if index_tree(root) != shown:
            raise ValueError(t("What changed is not what you were shown: look at it again"))
        git(root, "commit", "-m", message, hooks=True)
    except ValueError:
        if files is not None:  # Nothing was saved, so nothing stays staged either.
            git(root, "read-tree", before)
        raise
    return git(root, "rev-parse", "--short", "HEAD").strip()


def digest(root: Path, files: List[str], message: str) -> str:
    """Fingerprint of the message and of each file's bytes (used by a finished task)."""
    fingerprint = hashlib.sha256(message.encode("utf-8"))
    for name in files:
        fingerprint.update(b"\0" + name.encode("utf-8") + b"\0")
        target = root / name
        fingerprint.update(target.read_bytes() if target.is_file() else b"-missing-")
    return fingerprint.hexdigest()


def has_changes(root: Path, files: List[str]) -> bool:
    return bool(git(root, "status", "--porcelain", "-z", "--", *files).strip())


def mixed(root: Path, files: List[str]) -> List[str]:
    """Tracked files that already had changes: Anka cannot tell those from the task's own."""
    named = []
    for entry in git(root, "status", "--porcelain", "-z", "--", *files).split("\0"):
        if len(entry) > 3 and entry[:2] != "??" and entry[3:] in files:
            named.append(entry[3:])
    return named


def commit(root: Path, files: List[str], message: str, *, hooks: bool = True) -> str:
    """Commit exactly these files with this message; returns the short hash (a finished task)."""
    git(root, "add", "-A", "--", *files)
    git(root, "commit", "-m", message, "--", *files, hooks=hooks)
    return git(root, "rev-parse", "--short", "HEAD").strip()
