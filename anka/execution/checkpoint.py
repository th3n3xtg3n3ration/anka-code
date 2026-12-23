"""Restore points for applied changes, so unattended work can be undone."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from anka.workspace import atomic_write, config_root, resolve_workspace_path

MAX_CHECKPOINTS_PER_WORKSPACE = 50


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CheckpointStore:
    """Keep the previous content of every file a task replaced."""

    def __init__(self, root_path: Path, directory: Optional[Path] = None) -> None:
        self.root_path = root_path.resolve()
        workspace_key = sha256(str(self.root_path).encode("utf-8"))[:16]
        self.directory = (directory or config_root() / "checkpoints") / workspace_key

    def save(self, description: str, files: Dict[str, bytes]) -> str:
        """Record current contents for the given path -> new content mapping."""
        checkpoint_id = f"{time.time_ns():020d}-{uuid.uuid4().hex[:6]}"
        target = self.directory / checkpoint_id
        target.mkdir(parents=True, mode=0o700)
        entries: List[Dict[str, Any]] = []
        for index, (relative, new_content) in enumerate(files.items()):
            path = resolve_workspace_path(self.root_path, relative)
            entry: Dict[str, Any] = {"path": relative, "after": sha256(new_content), "blob": None}
            if path.is_file():
                entry["blob"] = f"{index}.blob"
                entry["mode"] = path.stat().st_mode & 0o777
                blob = target / entry["blob"]
                blob.write_bytes(path.read_bytes())
                blob.chmod(0o600)
            entries.append(entry)
        manifest = {"description": description, "files": entries}
        # Written last: a checkpoint without a manifest is ignored.
        atomic_write(target / "manifest.json", json.dumps(manifest).encode("utf-8"))
        for stale in self._list()[:-MAX_CHECKPOINTS_PER_WORKSPACE]:
            shutil.rmtree(stale, ignore_errors=True)
        return checkpoint_id

    def discard(self, checkpoint_id: str) -> None:
        shutil.rmtree(self._path(checkpoint_id), ignore_errors=True)

    def undo(self, checkpoint_id: Optional[str] = None) -> Dict[str, Any]:
        """Revert one checkpoint (the latest by default) unless files changed since."""
        available = self._list()
        if checkpoint_id is None:
            if not available:
                raise RuntimeError("There is nothing to undo in this workspace")
            directory = available[-1]
        else:
            directory = self._path(checkpoint_id)
            if directory not in available:
                raise RuntimeError(f"Unknown checkpoint: {checkpoint_id}")
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))

        for entry in manifest["files"]:
            path = resolve_workspace_path(self.root_path, entry["path"])
            if not path.is_file() or sha256(path.read_bytes()) != entry["after"]:
                raise RuntimeError(f"{entry['path']} changed after the task; undo it manually")
        for entry in manifest["files"]:
            path = resolve_workspace_path(self.root_path, entry["path"])
            if entry["blob"] is None:
                path.unlink()
            else:
                atomic_write(path, (directory / entry["blob"]).read_bytes())
                os.chmod(path, entry["mode"])
        shutil.rmtree(directory, ignore_errors=True)
        return manifest

    def _path(self, checkpoint_id: str) -> Path:
        if not re.fullmatch(r"[0-9]+-[0-9a-f]+", checkpoint_id):
            raise RuntimeError(f"Invalid checkpoint id: {checkpoint_id!r}")
        return self.directory / checkpoint_id

    def _list(self) -> List[Path]:
        if not self.directory.is_dir():
            return []
        return sorted(
            path for path in self.directory.iterdir() if (path / "manifest.json").is_file()
        )
