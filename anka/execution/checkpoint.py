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
from typing import Any, Dict, List, Optional, Sequence

from anka.workspace import atomic_write, config_root, resolve_workspace_path

MAX_CHECKPOINTS_PER_WORKSPACE = 50
MAX_FORGOTTEN = 5_000
FORGOTTEN = "Restore points of the oldest requests are gone, so the files cannot go back that far"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CheckpointStore:
    """Keep the previous content of every file a task replaced."""

    def __init__(self, root_path: Path, directory: Optional[Path] = None) -> None:
        self.root_path = root_path.resolve()
        workspace_key = sha256(str(self.root_path).encode("utf-8"))[:16]
        self.directory = (directory or config_root() / "checkpoints") / workspace_key

    def begin(self, description: str) -> RollingCheckpoint:
        """Start a checkpoint that grows while an agent works."""
        return RollingCheckpoint(self, description)

    def prune(self) -> None:
        """Forget the oldest checkpoints."""
        stale = self._list()[:-MAX_CHECKPOINTS_PER_WORKSPACE]
        if not stale:
            return
        # Their ids stay known, or they would look like something that was undone.
        names = [*self._forgotten(), *(path.name for path in stale)][-MAX_FORGOTTEN:]
        atomic_write(self.directory / "forgotten", "\n".join(names).encode("utf-8"))
        for path in stale:
            shutil.rmtree(path, ignore_errors=True)

    def _forgotten(self) -> List[str]:
        try:
            return (self.directory / "forgotten").read_text(encoding="utf-8").split()
        except OSError:
            return []

    def undo_all(self, checkpoint_ids: Sequence[str]) -> List[str]:
        """Revert several checkpoints, or none of them; return the paths.

        Ids that are gone were undone before.
        """
        if set(checkpoint_ids) & set(self._forgotten()):
            raise RuntimeError(FORGOTTEN)
        available = {path.name: path for path in self._list()}
        chosen = sorted((name for name in set(checkpoint_ids) if name in available), reverse=True)
        state: Dict[str, Optional[str]] = {}
        for name in chosen:
            manifest = json.loads((available[name] / "manifest.json").read_text(encoding="utf-8"))
            for entry in manifest["files"]:
                relative = entry["path"]
                if relative not in state:
                    path = resolve_workspace_path(self.root_path, relative)
                    state[relative] = _hash_of(path)
                blob = entry["blob"]
                before = sha256((available[name] / blob).read_bytes()) if blob else None
                if entry.get("mixed") or state[relative] not in (entry["after"], before):
                    raise RuntimeError(f"{relative} was changed by someone else in between")
                state[relative] = before
        for name in chosen:
            self.undo(name)
        return sorted(state)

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

        todo = []
        for entry in manifest["files"]:
            path = resolve_workspace_path(self.root_path, entry["path"])
            before = (directory / entry["blob"]).read_bytes() if entry["blob"] else None
            current = _hash_of(path)
            if entry.get("mixed"):
                raise RuntimeError(
                    f"{entry['path']} was also changed by someone else during the task; "
                    "undo it manually"
                )
            if current == (sha256(before) if before is not None else None):
                continue  # Never written, or put back by an undo that was interrupted.
            if current != entry["after"]:
                raise RuntimeError(f"{entry['path']} changed after the task; undo it manually")
            todo.append((path, before, entry))
        for path, before, entry in todo:
            if before is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(path, before)
                os.chmod(path, entry["mode"])
        shutil.rmtree(directory, ignore_errors=True)
        return manifest

    def written(self, checkpoint_id: str) -> Dict[str, Optional[str]]:
        """Return the hash of each file as the checkpoint's changes left it."""
        manifest = self._path(checkpoint_id) / "manifest.json"
        files = json.loads(manifest.read_text(encoding="utf-8"))["files"]
        return {entry["path"]: entry["after"] for entry in files}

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


def _hash_of(path: Path) -> Optional[str]:
    """Return the hash of a file, or None when nothing is there."""
    if path.is_file():
        return sha256(path.read_bytes())
    return "a folder" if path.exists() else None


class RollingCheckpoint:
    """Everything one agent turn changed, undone as a whole.

    The first content seen for a path is the one restored. The manifest is
    rewritten after each step, so an interrupted turn can be undone as well.
    """

    def __init__(self, store: CheckpointStore, description: str) -> None:
        self.store = store
        self.description = description
        self.id = f"{time.time_ns():020d}-{uuid.uuid4().hex[:6]}"
        self.directory = store.directory / self.id
        self.before: Dict[str, Optional[bytes]] = {}
        self.after: Dict[str, Optional[bytes]] = {}
        self._entries: Dict[str, Dict[str, Any]] = {}
        self._created_folders: List[Path] = []

    @property
    def changed(self) -> List[str]:
        """Paths whose content differs from the start of the turn."""
        return [path for path in self.before if self.before[path] != self.after[path]]

    def record(
        self, relative: str, before: Optional[bytes], after: Optional[bytes], mode: int = 0o644
    ) -> None:
        """Note a change; None stands for "does not exist"."""
        if relative not in self.before:
            entry: Dict[str, Any] = {"path": relative, "blob": None}
            if before is not None:
                self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                entry.update(blob=f"{len(self._entries)}.blob", mode=mode)
                blob = self.directory / entry["blob"]
                blob.write_bytes(before)
                blob.chmod(0o600)
            # Only now, or a full disk would leave half a record behind.
            self.before[relative] = before
            self._entries[relative] = entry
        elif before is not None and before != self.after[relative]:
            # Someone else saved the file in between; an undo would throw that work away.
            self._entries[relative]["mixed"] = True
        self.after[relative] = after
        self._entries[relative]["after"] = None if after is None else sha256(after)
        self._save()

    def write(self, relative: str, content: Optional[bytes], new_mode: int = 0o644) -> None:
        """Change one file (None deletes it) after recording what it held."""
        path = resolve_workspace_path(self.store.root_path, relative)
        exists = path.is_file()
        before = path.read_bytes() if exists else None
        mode = path.stat().st_mode & 0o777 if exists else new_mode
        known, earlier = relative in self.before, self.after.get(relative)
        self.record(relative, before, content, mode)
        try:
            self._put(path, content, mode)
        except OSError:
            if (path.read_bytes() if path.is_file() else None) == before:
                # Nothing happened, and nothing must stand in the way of an undo.
                if known:
                    self.record(relative, content, earlier)
                else:
                    del self.before[relative], self.after[relative], self._entries[relative]
                    self._save()
            raise

    def _put(self, path: Path, content: Optional[bytes], mode: int) -> None:
        if content is None:
            path.unlink(missing_ok=True)
            return
        folder = path.parent
        while not folder.exists():
            self._created_folders.append(folder)
            folder = folder.parent
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, content)
        path.chmod(mode)

    def roll_back(self) -> None:
        """Put everything back at once, after a change could not be completed."""
        for relative, before in self.before.items():
            path = resolve_workspace_path(self.store.root_path, relative)
            if before is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(path, before)
                path.chmod(self._entries[relative]["mode"])
            elif path.is_file():
                path.unlink()
        for folder in sorted(self._created_folders, key=lambda item: len(item.parts), reverse=True):
            try:
                folder.rmdir()
            except OSError:
                pass  # Someone else put something there.
        shutil.rmtree(self.directory, ignore_errors=True)

    def _save(self) -> None:
        changed = self.changed
        if not changed:
            (self.directory / "manifest.json").unlink(missing_ok=True)
            return
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        manifest = {
            "description": self.description,
            "files": [self._entries[path] for path in changed],
        }
        atomic_write(self.directory / "manifest.json", json.dumps(manifest).encode("utf-8"))

    def finish(self) -> None:
        """Drop an empty checkpoint and make room for new ones."""
        if not self.changed:
            shutil.rmtree(self.directory, ignore_errors=True)
        self.store.prune()
