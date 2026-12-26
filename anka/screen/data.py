"""
Read-only data collectors for the Anka screen.

Everything here only reads: session JSON files, spec folders and the git
state of the workspace. Provider credentials and config files are never read
or returned.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from anka import __version__

MAX_SESSION_FILE_BYTES = 5 * 1024 * 1024
MAX_SESSIONS = 20
MAX_TURNS_PER_SESSION = 10
MAX_PROMPT_CHARS = 300
MAX_CHANGED_FILES = 100
MAX_DIFF_CHARS_PER_FILE = 50_000
MAX_DIFF_CHARS_TOTAL = 200_000
MAX_SPECS = 50
MAX_SPEC_FILES = 20
MAX_SPEC_CHARS_PER_FILE = 50_000
MAX_SPEC_CHARS_TOTAL = 200_000
GIT_TIMEOUT_SECONDS = 5

SPEC_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
SPEC_SUFFIXES = {".md", ".txt"}

# Files whose contents are never shown: config, credentials and key material.
SENSITIVE_NAME_PATTERNS = [
    re.compile(r"^\.?anka\.yaml$"),
    re.compile(r"^credentials", re.IGNORECASE),
    re.compile(r"^\.env(\..*)?$"),
    re.compile(r"\.(pem|key|p12|pfx)$", re.IGNORECASE),
    re.compile(r"^id_(rsa|ed25519|ecdsa)"),
]

# Anything that looks like a provider key or a key/value secret pair.
REDACT_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(
        r"(?i)((?:api[_-]?key|secret|password|token|credential)[A-Za-z_]*[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+"
    ),
]


def redact(text: str) -> str:
    """Mask provider keys and key/value secrets in text shown on the screen."""
    out = text
    for pattern in REDACT_PATTERNS:
        if pattern.groups:
            out = pattern.sub(lambda m: m.group(1) + "[redacted]", out)
        else:
            out = pattern.sub("[redacted]", out)
    return out


def is_sensitive_name(name: str) -> bool:
    return any(pattern.search(name) for pattern in SENSITIVE_NAME_PATTERNS)


def _clip(text: str, limit: int) -> Tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ScreenData:
    """Collects the read-only snapshot served by the screen API."""

    def __init__(self, workspace: Path, sessions_dir: Optional[Path] = None) -> None:
        self.workspace = workspace.expanduser().resolve()
        if sessions_dir is None:
            configured = os.environ.get("ANKA_CONFIG_DIR")
            root = Path(configured).expanduser() if configured else Path.home() / ".anka"
            sessions_dir = root / "sessions"
        self.sessions_dir = sessions_dir

    # ----- overview -------------------------------------------------------

    def overview(self) -> Dict[str, Any]:
        git_root = self._git_root()
        return {
            "generated_at": _now_iso(),
            "anka_version": __version__,
            "workspace_name": self.workspace.name or str(self.workspace),
            "is_git_repository": git_root is not None,
            "plan": {
                "available": False,
                "note": "Anka does not persist a plan yet, so none is shown.",
            },
        }

    # ----- sessions and recent tasks -------------------------------------

    def sessions(self) -> Dict[str, Any]:
        sessions: List[Dict[str, Any]] = []
        recent: List[Dict[str, Any]] = []
        for path in self._session_files():
            data = self._load_session(path)
            if data is None:
                continue
            turns = data.get("turns") if isinstance(data.get("turns"), list) else []
            turn_items = [self._turn_summary(t) for t in turns if isinstance(t, dict)]
            session_id = str(data.get("session_id") or path.stem)
            sessions.append(
                {
                    "session_id": session_id,
                    "model_name": str(data.get("model_name") or ""),
                    "created_at": str(data.get("created_at") or ""),
                    "turn_count": len(turn_items),
                    "total_tokens": _as_number(data.get("total_tokens")),
                    "total_cost_usd": _as_number(data.get("total_cost_usd")),
                    "recent_turns": turn_items[-MAX_TURNS_PER_SESSION:],
                }
            )
            for item in turn_items:
                recent.append({**item, "session_id": session_id})
        recent.sort(key=lambda item: item.get("timestamp") or "", reverse=True)
        return {
            "sessions": sessions[:MAX_SESSIONS],
            "recent_tasks": recent[:MAX_SESSIONS],
            "sessions_dir": str(self.sessions_dir),
        }

    def _session_files(self) -> List[Path]:
        if not self.sessions_dir.is_dir():
            return []
        files = [p for p in self.sessions_dir.glob("*.json") if p.is_file() and not p.is_symlink()]
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return files[:MAX_SESSIONS]

    def _load_session(self, path: Path) -> Optional[Dict[str, Any]]:
        try:
            if path.stat().st_size > MAX_SESSION_FILE_BYTES:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def _turn_summary(turn: Dict[str, Any]) -> Dict[str, Any]:
        prompt, _ = _clip(str(turn.get("user_prompt") or ""), MAX_PROMPT_CHARS)
        return {
            "timestamp": str(turn.get("timestamp") or ""),
            "prompt": redact(prompt),
            "intent_group": str(turn.get("intent_group") or ""),
            "model_name": str(turn.get("model_name") or ""),
            "cost_usd": _as_number(turn.get("cost_usd")),
        }

    # ----- approvals -----------------------------------------------------

    def approvals(self) -> Dict[str, Any]:
        return {
            "items": [],
            "note": "Approvals are handled in the terminal and are not persisted yet.",
        }

    # ----- file changes --------------------------------------------------

    def changes(self) -> Dict[str, Any]:
        git_root = self._git_root()
        if git_root is None:
            return {"is_git_repository": False, "files": [], "truncated": False}
        entries = self._git_status(git_root)
        files: List[Dict[str, Any]] = []
        budget = MAX_DIFF_CHARS_TOTAL
        for status, rel_path, old_path in entries[:MAX_CHANGED_FILES]:
            item: Dict[str, Any] = {
                "path": rel_path,
                "status": status,
                "diff": "",
                "diff_truncated": False,
                "diff_omitted": None,
            }
            if old_path:
                item["renamed_from"] = old_path
            if is_sensitive_name(Path(rel_path).name):
                item["diff_omitted"] = "Sensitive or config file: contents are not shown."
            elif status == "untracked":
                item["diff_omitted"] = "New untracked file: no diff is shown."
            elif budget > 0:
                diff = self._git_diff(git_root, rel_path)
                diff, cut = _clip(redact(diff), min(MAX_DIFF_CHARS_PER_FILE, budget))
                budget -= len(diff)
                item["diff"] = diff
                item["diff_truncated"] = cut
            else:
                item["diff_omitted"] = "Diff budget for this view is used up."
            files.append(item)
        return {
            "is_git_repository": True,
            "files": files,
            "total_files": len(entries),
            "truncated": len(entries) > MAX_CHANGED_FILES,
        }

    def _git_root(self) -> Optional[Path]:
        out = self._git(self.workspace, ["rev-parse", "--show-toplevel"])
        if out is None:
            return None
        root = Path(out.strip())
        return root if root.is_dir() else None

    def _git_status(self, root: Path) -> List[Tuple[str, str, Optional[str]]]:
        out = self._git(root, ["status", "--porcelain=v1", "-z", "--untracked-files=all"])
        if not out:
            return []
        tokens = out.split("\0")
        entries: List[Tuple[str, str, Optional[str]]] = []
        i = 0
        while i < len(tokens):
            token = tokens[i]
            i += 1
            if len(token) < 4:
                continue
            code, path = token[:2], token[3:]
            old_path: Optional[str] = None
            if "R" in code or "C" in code:
                old_path = tokens[i] if i < len(tokens) else None
                i += 1
            if code == "??":
                status = "untracked"
            elif "D" in code:
                status = "deleted"
            elif "A" in code:
                status = "added"
            elif "R" in code:
                status = "renamed"
            else:
                status = "modified"
            entries.append((status, path, old_path))
        return entries

    def _git_diff(self, root: Path, rel_path: str) -> str:
        out = self._git(
            root,
            ["diff", "--no-color", "--no-ext-diff", "HEAD", "--", rel_path],
        )
        return out or ""

    @staticmethod
    def _git(cwd: Path, args: List[str]) -> Optional[str]:
        env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
        try:
            result = subprocess.run(
                ["git", *args],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=GIT_TIMEOUT_SECONDS,
                env=env,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        return result.stdout

    # ----- specs ---------------------------------------------------------

    def specs(self) -> Dict[str, Any]:
        items: List[Dict[str, Any]] = []
        budget = MAX_SPEC_CHARS_TOTAL
        for root in self._spec_roots():
            for folder in sorted(root.iterdir(), key=lambda p: p.name):
                if len(items) >= MAX_SPECS:
                    break
                if not folder.is_dir() or folder.is_symlink():
                    continue
                if not SPEC_NAME_RE.match(folder.name):
                    continue
                files = self._spec_files(root, folder)
                docs: List[Dict[str, Any]] = []
                for file_path in files[:MAX_SPEC_FILES]:
                    rel = file_path.relative_to(self.workspace).as_posix()
                    text = self._read_inside(root, file_path)
                    if text is None:
                        continue
                    text, cut = _clip(redact(text), min(MAX_SPEC_CHARS_PER_FILE, max(budget, 0)))
                    budget -= len(text)
                    docs.append({"path": rel, "content": text, "truncated": cut})
                items.append(
                    {
                        "name": folder.name,
                        "root": root.relative_to(self.workspace).as_posix(),
                        "files": [p.relative_to(folder).as_posix() for p in files],
                        "documents": docs,
                    }
                )
        return {"specs": items, "note": "Reads anka/specs/<name>/ and specs/<name>/."}

    def _spec_roots(self) -> List[Path]:
        roots = []
        for candidate in (self.workspace / "anka" / "specs", self.workspace / "specs"):
            if candidate.is_dir() and not candidate.is_symlink():
                roots.append(candidate)
        return roots

    def _spec_files(self, root: Path, folder: Path) -> List[Path]:
        found: List[Path] = []
        for path in sorted(folder.rglob("*")):
            if len(found) >= MAX_SPEC_FILES:
                break
            if path.is_symlink() or not path.is_file():
                continue
            if path.suffix.lower() not in SPEC_SUFFIXES or is_sensitive_name(path.name):
                continue
            if len(path.relative_to(folder).parts) > 3:
                continue
            if not _is_inside(path, root):
                continue
            found.append(path)
        return found

    def _read_inside(self, root: Path, path: Path) -> Optional[str]:
        if not _is_inside(path, root):
            return None
        try:
            if path.stat().st_size > MAX_SPEC_CHARS_TOTAL * 4:
                return None
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None


def _is_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return True


def _as_number(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return value
    return 0.0
