"""The workspace's changes against its last commit, read without running Git's filters.

A repository's own Git configuration can start programs: a file monitor, clean and
smudge filters, a textconv or an external diff. So this only lists paths and reads
blobs with plumbing commands, and compares the bytes in Python. No ``git status``
or ``git diff`` runs here.
"""

from __future__ import annotations

import difflib
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from anka.execution.isolation import user_environment
from anka.execution.process import GIT
from anka.screen.privacy import CONTROL_CHARS, clean_text, is_sensitive_name, redact

GIT_TIMEOUT_SECONDS = 10
MAX_CHANGED_FILES = 100
MAX_BLOB_BYTES = 2 * 1024 * 1024
MAX_DIFF_CHARS_PER_FILE = 50_000
MAX_DIFF_CHARS_TOTAL = 200_000
GITLINK_MODE = "160000"  # A submodule: a commit of another repository, not a file.

Entry = Tuple[str, str, Optional[bytes], Optional[bytes]]


def _git(root: Path, args: List[str]) -> Optional[bytes]:
    # The variables of a repository are not ours to follow; the user's own remain.
    env = {name: value for name, value in user_environment().items() if not name.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    try:
        result = subprocess.run(
            [*GIT, *args],
            cwd=str(root),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=GIT_TIMEOUT_SECONDS,
            env=env,
            check=False,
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


def _head_blobs(root: Path) -> Optional[Dict[str, str]]:
    """Path to blob id of the last commit; None when there is no commit yet."""
    out = _git(root, ["ls-tree", "-r", "-z", "--full-tree", "HEAD"])
    if out is None:
        return None
    blobs: Dict[str, str] = {}
    for record in out.split(b"\0"):
        meta, _, raw_path = record.partition(b"\t")
        fields = meta.split()
        if len(fields) == 3 and fields[1] == b"blob" and raw_path:
            blobs[os.fsdecode(raw_path)] = fields[2].decode("ascii")
    return blobs


def _index_paths(root: Path) -> set:
    out = _git(root, ["ls-files", "-s", "-z"]) or b""
    paths = set()
    for record in out.split(b"\0"):
        meta, _, raw_path = record.partition(b"\t")
        if raw_path and not meta.startswith(GITLINK_MODE.encode("ascii")):
            paths.add(os.fsdecode(raw_path))
    return paths


def _untracked(root: Path) -> List[str]:
    out = _git(root, ["ls-files", "--others", "--exclude-standard", "-z"]) or b""
    return [os.fsdecode(raw) for raw in out.split(b"\0") if raw and not raw.endswith(b"/")]


def _worktree_bytes(root: Path, rel: str) -> Optional[bytes]:
    """The bytes of a regular file of the project; links and folders are never followed."""
    path = root / rel
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BLOB_BYTES:
            return None
        return path.read_bytes()
    except OSError:
        return None


def _blob_bytes(root: Path, oid: str) -> Optional[bytes]:
    data = _git(root, ["cat-file", "blob", oid])
    return data if data is not None and len(data) <= MAX_BLOB_BYTES else None


def _entries(root: Path) -> List[Entry]:
    head = _head_blobs(root) or {}
    index = _index_paths(root)
    entries: List[Entry] = []
    for rel in sorted(set(head) | index):
        in_head = rel in head
        path = root / rel
        present = path.is_file() or path.is_symlink()
        if in_head and not present:
            entries.append(("deleted", rel, _blob_bytes(root, head[rel]), None))
        elif present and not in_head and rel in index:
            entries.append(("added", rel, None, _worktree_bytes(root, rel)))
        elif present and in_head:
            before = _blob_bytes(root, head[rel])
            after = _worktree_bytes(root, rel)
            if before is None or after is None or before != after:
                entries.append(("modified", rel, before, after))
    entries.extend(("untracked", rel, None, None) for rel in _untracked(root))
    return entries


def _unified(rel: str, before: Optional[bytes], after: Optional[bytes]) -> str:
    if (before and b"\0" in before) or (after and b"\0" in after):
        return ""
    old = (before or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
    new = (after or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
    names = {
        "from": f"a/{rel}" if before is not None else "/dev/null",
        "to": f"b/{rel}" if after is not None else "/dev/null",
    }
    lines = difflib.unified_diff(old, new, fromfile=names["from"], tofile=names["to"], n=3)
    return "".join(lines)


def _item(
    status: str, rel: str, before: Optional[bytes], after: Optional[bytes], budget: int
) -> Tuple[Dict[str, Any], int]:
    item: Dict[str, Any] = {
        "path": clean_text(rel, 500),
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
    if (before is None and status != "added") or (after is None and status != "deleted"):
        item["diff_omitted"] = "A link, a folder or a file too large to show: no diff is shown."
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
    """The changed files of the repository that holds the workspace, newest state."""
    root = _toplevel(workspace)
    if root is None:
        return {"is_git_repository": False, "files": [], "total_files": 0, "truncated": False}
    entries = _entries(root)
    files: List[Dict[str, Any]] = []
    budget = MAX_DIFF_CHARS_TOTAL
    for status, rel, before, after in entries[:MAX_CHANGED_FILES]:
        item, budget = _item(status, rel, before, after, budget)
        files.append(item)
    return {
        "is_git_repository": True,
        "files": files,
        "total_files": len(entries),
        "truncated": len(entries) > MAX_CHANGED_FILES,
    }
