# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The workspace's changes against its last commit, read without running Git's filters.

A repository's own Git configuration can start programs: a file monitor, clean and
smudge filters, a textconv or an external diff. So this only lists paths and reads
blobs with plumbing commands (ls-files, ls-tree, cat-file), and compares the
content in Python by computing Git's own blob ids. No ``git status`` or
``git diff`` runs here.

A refresh starts a fixed number of programs, whatever the number of files:
one for the repository, one for its index, one for its last commit, one for
untracked files, and at most two to read the blobs of files that really changed.
Hashing is cached per file by size, modification time and inode.
"""

from __future__ import annotations

import difflib
import hashlib
import os
import subprocess
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from anka.execution.isolation import user_environment
from anka.execution.process import GIT
from anka.screen.privacy import CONTROL_CHARS, is_sensitive_name, redact

GIT_TIMEOUT_SECONDS = 10
MAX_CHANGED_FILES = 100
MAX_BLOB_BYTES = 2 * 1024 * 1024
MAX_READ_BYTES = 64 * 1024 * 1024  # Blobs read in one refresh, in all.
MAX_DIFF_CHARS_PER_FILE = 50_000
MAX_DIFF_CHARS_TOTAL = 200_000
MAX_CACHE_ENTRIES = 50_000
CHUNK_BYTES = 1024 * 1024
GITLINK_MODE = b"160000"
LFS_PREFIX = b"version https://git-lfs"
LFS_POINTER_MAX = 1024

_CACHE: "OrderedDict[Tuple[str, str], Tuple[Tuple[int, int, int], Fingerprint]]" = OrderedDict()
_CACHE_LOCK = threading.Lock()


@dataclass(frozen=True)
class Fingerprint:
    """What a file's bytes hash to; nothing of the content is kept."""

    raw: str  # Git's blob id of the bytes as they are.
    lf: str  # The same with CRLF turned into LF; "" when there is no CRLF.
    sha256: str
    size: int
    link: bool = False


def _git(root: Path, args: List[str], data: Optional[bytes] = None) -> Optional[bytes]:
    # The variables of a repository are not ours to follow; the user's own remain.
    env = {name: value for name, value in user_environment().items() if not name.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    stdin = {"input": data} if data is not None else {"stdin": subprocess.DEVNULL}
    try:
        result = subprocess.run(
            [*GIT, *args],
            cwd=str(root),
            capture_output=True,
            timeout=GIT_TIMEOUT_SECONDS,
            env=env,
            check=False,
            **stdin,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def _toplevel(workspace: Path) -> Optional[Path]:
    out = _git(workspace, ["rev-parse", "--show-toplevel"])
    if not out:
        return None
    root = Path(os.fsdecode(out.rstrip(b"\n")))
    return root if root.is_dir() else None


def is_repository(workspace: Path) -> bool:
    """Whether the workspace is inside a Git repository; starts one program at most."""
    return _toplevel(workspace) is not None


def _head_blobs(root: Path) -> Dict[str, str]:
    """Path to blob id of the last commit; empty when there is no commit yet."""
    out = _git(root, ["ls-tree", "-r", "-z", "--full-tree", "HEAD"]) or b""
    blobs: Dict[str, str] = {}
    for record in out.split(b"\0"):
        meta, _, raw_path = record.partition(b"\t")
        fields = meta.split()
        if len(fields) == 3 and fields[1] == b"blob" and raw_path:
            blobs[os.fsdecode(raw_path)] = fields[2].decode("ascii")
    return blobs


def _index_blobs(root: Path) -> Dict[str, str]:
    out = _git(root, ["ls-files", "-s", "-z"]) or b""
    blobs: Dict[str, str] = {}
    for record in out.split(b"\0"):
        meta, _, raw_path = record.partition(b"\t")
        fields = meta.split()
        if raw_path and len(fields) == 3 and fields[0] != GITLINK_MODE:
            blobs[os.fsdecode(raw_path)] = fields[1].decode("ascii")
    return blobs


def _untracked(root: Path) -> List[str]:
    out = _git(root, ["ls-files", "--others", "--exclude-standard", "-z"]) or b""
    return [os.fsdecode(raw) for raw in out.split(b"\0") if raw and not raw.endswith(b"/")]


def _algorithm(ids: List[str]) -> str:
    """Git names objects with SHA-1, or with SHA-256 in repositories made that way."""
    return "sha256" if any(len(oid) == 64 for oid in ids) else "sha1"


def _blob_id(algo: str, content: bytes) -> str:
    return hashlib.new(algo, b"blob %d\0" % len(content) + content).hexdigest()


def _inside(root: Path, path: Path) -> bool:
    """Whether the file really lies in the project, not behind a folder that is a link."""
    try:
        return os.path.realpath(path).startswith(os.path.realpath(root) + os.sep)
    except (OSError, ValueError):
        return False


def _measure(path: Path, size: int, algo: str) -> Optional[Fingerprint]:
    """Hash a file in chunks; only a file of at most MAX_BLOB_BYTES is kept for its CRLF form."""
    git = hashlib.new(algo, b"blob %d\0" % size)
    digest = hashlib.sha256()
    kept: Optional[List[bytes]] = [] if size <= MAX_BLOB_BYTES else None
    total = 0
    try:
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                git.update(chunk)
                digest.update(chunk)
                if kept is not None:
                    kept.append(chunk)
    except OSError:
        return None
    if total != size:
        return None  # Changed while it was read.
    lf = ""
    if kept is not None:
        content = b"".join(kept)
        if b"\r\n" in content:
            lf = _blob_id(algo, content.replace(b"\r\n", b"\n"))
    return Fingerprint(git.hexdigest(), lf, digest.hexdigest(), size)


def _fingerprint(root: Path, rel: str, algo: str) -> Optional[Fingerprint]:
    """The fingerprint of a project file; links are described by their target, never followed."""
    path = root / rel
    if path.is_symlink():
        name = os.readlink(path)
        if os.name == "nt":  # Git records a link without the \\?\ prefix, with forward slashes.
            name = (name[4:] if name.startswith("\\\\?\\") else name).replace("\\", "/")
        target = os.fsencode(name)
        return Fingerprint(
            _blob_id(algo, target), "", hashlib.sha256(target).hexdigest(), len(target), True
        )
    if not path.is_file() or not _inside(root, path):
        return None
    try:
        info = path.stat()
    except OSError:
        return None
    key = (str(path), algo)
    stamp = (info.st_size, info.st_mtime_ns, info.st_ino)
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is not None and hit[0] == stamp:
            _CACHE.move_to_end(key)
            return hit[1]
    fingerprint = _measure(path, info.st_size, algo)
    if fingerprint is None:
        return None
    with _CACHE_LOCK:
        _CACHE[key] = (stamp, fingerprint)
        _CACHE.move_to_end(key)
        while len(_CACHE) > MAX_CACHE_ENTRIES:
            _CACHE.popitem(last=False)
    return fingerprint


def _read_blobs(root: Path, oids: Set[str], limit: int) -> Dict[str, bytes]:
    """The content of the blobs of at most ``limit`` bytes, read by two programs at most."""
    if not oids:
        return {}
    wanted = "\n".join(sorted(oids)).encode("ascii") + b"\n"
    sizes = _git(root, ["cat-file", "--batch-check"], wanted) or b""
    small: List[str] = []
    budget = MAX_READ_BYTES
    for line in sizes.splitlines():
        fields = line.split()
        if len(fields) != 3 or fields[1] != b"blob":
            continue
        size = int(fields[2])
        if size <= limit and size <= budget:
            small.append(fields[0].decode("ascii"))
            budget -= size
    if not small:
        return {}
    out = _git(root, ["cat-file", "--batch"], ("\n".join(small) + "\n").encode("ascii")) or b""
    contents: Dict[str, bytes] = {}
    position = 0
    while position < len(out):
        end = out.find(b"\n", position)
        if end < 0:
            break
        fields = out[position:end].split()
        position = end + 1
        if len(fields) != 3 or fields[1] != b"blob":
            continue  # "missing": there is no content line after it.
        size = int(fields[2])
        contents[fields[0].decode("ascii")] = out[position : position + size]
        position += size + 1
    return contents


def _lfs_pointer(content: bytes) -> Optional[Tuple[str, int]]:
    """The sha256 and size that a Git LFS pointer names, or None for any other content."""
    if len(content) > LFS_POINTER_MAX or not content.startswith(LFS_PREFIX):
        return None
    fields: Dict[str, str] = {}
    for line in content.decode("utf-8", errors="replace").splitlines():
        key, _, value = line.partition(" ")
        fields[key] = value
    oid = fields.get("oid", "")
    if not oid.startswith("sha256:") or not fields.get("size", "").isdigit():
        return None
    return oid[len("sha256:") :], int(fields["size"])


@dataclass
class _Pending:
    status: str
    rel: str
    head: str  # Blob id in the last commit; "" for a new file.
    now: Optional[Fingerprint]  # None when the file is gone or cannot be read here.
    present: bool


def _pending(root: Path, head: Dict[str, str], index: Dict[str, str], algo: str) -> List[_Pending]:
    found: List[_Pending] = []
    for rel in sorted(set(head) | set(index)):
        in_head = rel in head
        present = (root / rel).is_file() or (root / rel).is_symlink()
        if in_head and not present:
            found.append(_Pending("deleted", rel, head[rel], None, False))
        elif present and not in_head and rel in index:
            found.append(_Pending("added", rel, "", None, True))
        elif present and in_head:
            now = _fingerprint(root, rel, algo)
            if now is not None and (now.raw == head[rel] or (now.lf and now.lf == head[rel])):
                continue  # Same bytes, or the same text with CRLF line ends.
            found.append(_Pending("modified", rel, head[rel], now, True))
    return found


def _settle(root: Path, found: List[_Pending]) -> List[_Pending]:
    """Drop modified files that are Git LFS files whose content is the one the pointer names."""
    modified = [item for item in found if item.status == "modified" and item.now is not None]
    pointers = _read_blobs(root, {item.head for item in modified}, LFS_POINTER_MAX)
    same: Set[str] = set()
    for item in modified:
        pointer = _lfs_pointer(pointers[item.head]) if item.head in pointers else None
        if pointer is not None and item.now is not None:
            if (item.now.sha256, item.now.size) == pointer:
                same.add(item.rel)
    return [item for item in found if item.rel not in same]


def _worktree_bytes(root: Path, rel: str) -> Optional[bytes]:
    path = root / rel
    try:
        if path.is_symlink() or not path.is_file() or not _inside(root, path):
            return None
        if path.stat().st_size > MAX_BLOB_BYTES:
            return None
        return path.read_bytes()
    except OSError:
        return None


def _unified(rel: str, before: Optional[bytes], after: Optional[bytes]) -> str:
    if (before and b"\0" in before) or (after and b"\0" in after):
        return ""
    # Line ends do not count: a CRLF checkout must not show every line as changed.
    old = (before or b"").replace(b"\r\n", b"\n").decode("utf-8", errors="replace")
    new = (after or b"").replace(b"\r\n", b"\n").decode("utf-8", errors="replace")
    old_lines, new_lines = old.splitlines(keepends=True), new.splitlines(keepends=True)
    names = {
        "from": f"a/{rel}" if before is not None else "/dev/null",
        "to": f"b/{rel}" if after is not None else "/dev/null",
    }
    lines = difflib.unified_diff(
        old_lines, new_lines, fromfile=names["from"], tofile=names["to"], n=3
    )
    return "".join(lines)


def _item(
    root: Path,
    status: str,
    rel: str,
    before: Optional[bytes],
    budget: int,
    is_link: bool,
) -> Tuple[Dict[str, Any], int]:
    item: Dict[str, Any] = {
        "path": CONTROL_CHARS.sub("", rel)[:500],
        "status": status,
        "diff": "",
        "diff_truncated": False,
        "diff_omitted": None,
        "additions": 0,
        "deletions": 0,
    }
    if is_sensitive_name(Path(rel).name):
        item["diff_omitted"] = "Sensitive or config file: contents are not shown."
        return item, budget
    if status == "untracked":
        item["diff_omitted"] = "New untracked file: no diff is shown."
        return item, budget
    if is_link:
        item["diff_omitted"] = "A link: its target is not shown."
        return item, budget
    after = None if status == "deleted" else _worktree_bytes(root, rel)
    if (status != "added" and before is None) or (status != "deleted" and after is None):
        item["diff_omitted"] = "No diff: the file is too large or cannot be read here."
        return item, budget
    if budget <= 0:
        item["diff_omitted"] = "Diff budget for this view is used up."
        return item, budget
    text = _unified(rel, before, after)
    if not text:
        item["diff_omitted"] = "Binary file: no diff is shown."
        return item, budget
    limit = min(MAX_DIFF_CHARS_PER_FILE, budget)
    text = redact(CONTROL_CHARS.sub("", text))
    item["diff"], item["diff_truncated"] = text[:limit], len(text) > limit
    item["additions"] = sum(1 for x in text.splitlines() if x.startswith("+") and x[:3] != "+++")
    item["deletions"] = sum(1 for x in text.splitlines() if x.startswith("-") and x[:3] != "---")
    return item, budget - len(item["diff"])


def collect(workspace: Path) -> Dict[str, Any]:
    """The changed files of the repository that holds the workspace, against its last commit."""
    root = _toplevel(workspace)
    if root is None:
        return {"is_git_repository": False, "files": [], "total_files": 0, "truncated": False}
    head = _head_blobs(root)
    index = _index_blobs(root)
    algo = _algorithm(list(head.values()) + list(index.values()))
    found = _settle(root, _pending(root, head, index, algo))
    shown = found[:MAX_CHANGED_FILES]
    # Only the blobs that are shown are read in full.
    needed = {item.head for item in shown if item.head and item.status != "added"}
    contents = _read_blobs(root, needed, MAX_BLOB_BYTES)
    entries = [
        (item.status, item.rel, contents.get(item.head) if item.head else None) for item in shown
    ]
    untracked = _untracked(root)
    entries.extend(("untracked", rel, None) for rel in untracked)
    total = len(found) + len(untracked)
    files: List[Dict[str, Any]] = []
    budget = MAX_DIFF_CHARS_TOTAL
    for status, rel, before in entries[:MAX_CHANGED_FILES]:
        is_link = (root / rel).is_symlink()
        item, budget = _item(root, status, rel, before, budget, is_link)
        files.append(item)
    return {
        "is_git_repository": True,
        "files": files,
        "total_files": total,
        "truncated": total > MAX_CHANGED_FILES,
    }
