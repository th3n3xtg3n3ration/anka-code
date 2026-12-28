# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Restore points for applied changes, so unattended work can be undone."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
import uuid
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from anka.cli.language import t
from anka.execution import takeback, why
from anka.execution.copies import Content, allocated, clear_abandoned, copy_file, digest, put_back
from anka.workspace import atomic_write, config_root, resolve_workspace_path

MAX_CHECKPOINTS_PER_WORKSPACE = 50
# What the large files in the checkpoints of all projects may take together.
MAX_LARGE_BYTES = 5_000_000_000
MAX_FORGOTTEN = 5_000
FORGOTTEN = "Restore points of the oldest requests are gone, so the files cannot go back that far"


def _target(
    root: Path, entry_path: str, folder: Optional[str] = None, kept_test: bool = False
) -> Path:
    """The file a change names: in the project, or in a folder the user let Anka change for one
    conversation, named as "alias:path" and recorded with its real folder in the manifest."""
    if folder:
        return resolve_workspace_path(Path(folder), entry_path.partition(":")[2], kept_test)
    return resolve_workspace_path(root, entry_path, kept_test)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CheckpointStore:
    """Keep the previous content of every file a task replaced."""

    def __init__(self, root_path: Path, directory: Optional[Path] = None) -> None:
        self.root_path = root_path.resolve()
        workspace_key = sha256(str(self.root_path).encode("utf-8"))[:16]
        self._base = directory or config_root() / "checkpoints"
        self.directory = self._base / workspace_key
        # Where a session keeps the files as they were before a command.
        self.copies = self._base / "copies"

    def begin(self, description: str, task: str = "") -> RollingCheckpoint:
        """Start a checkpoint that grows while an agent works; ``task`` names the queued task."""
        return RollingCheckpoint(self, description, task)

    def ids(self) -> List[str]:
        """The ids of the restore points kept, oldest first."""
        return [path.name for path in self._list()]

    def tagged(self, task: str) -> List[str]:
        """The checkpoints that a queued task wrote, oldest first."""
        found = []
        for directory in self._list():
            manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            if task and manifest.get("task") == task:
                found.append(directory.name)
        return found

    def prune(self) -> None:
        """Forget the oldest checkpoints."""
        for stale in self._list()[:-MAX_CHECKPOINTS_PER_WORKSPACE]:
            _forget(stale)

    def prune_large(self, current: str) -> None:
        """Forget the oldest checkpoints of all projects once large files take too much."""
        sizes: Dict[Path, int] = {}
        for blob in self._base.glob("*/*/*.large"):
            try:
                sizes[blob.parent] = sizes.get(blob.parent, 0) + allocated(blob.stat())
            except OSError:
                continue  # Another Anka was faster.
        try:
            free = shutil.disk_usage(self._base).free
        except OSError:
            return
        left = min(MAX_LARGE_BYTES, (free + sum(sizes.values())) // 2)
        for directory in sorted(sizes, key=lambda path: path.name, reverse=True):
            left -= sizes[directory]
            if left >= 0 or directory.name == current:
                continue
            # Those before it could no longer be undone in order.
            for older in directory.parent.glob("[0-9]*"):
                if older.name <= directory.name and older.name != current:
                    _forget(older)

    def clear_abandoned(self) -> None:
        """Delete what sessions that crashed have left behind."""
        clear_abandoned(self.copies)

    def undo_all(self, checkpoint_ids: Sequence[str]) -> List[str]:
        """Revert several checkpoints, or none of them; return the paths.

        Other ids that are gone were undone before.
        """
        available = {path.name: path for path in self._list()}
        if set(checkpoint_ids) & _forgotten(self.directory):
            raise RuntimeError(t(FORGOTTEN))
        chosen = sorted((name for name in set(checkpoint_ids) if name in available), reverse=True)
        for name in chosen:
            self._refuse_locked(available[name])
        state: Dict[str, Optional[str]] = {}
        for name in chosen:
            manifest = json.loads((available[name] / "manifest.json").read_text(encoding="utf-8"))
            for entry in manifest["files"]:
                relative = entry["path"]
                if relative not in state:
                    path = _target(self.root_path, relative, entry.get("folder"), True)
                    state[relative] = _state(path)
                before = _before(entry, available[name])
                if entry.get("mixed") or state[relative] not in (entry["after"], before):
                    raise RuntimeError(
                        t("{path} was changed by someone else in between", path=relative)
                    )
                state[relative] = before
        for name in chosen:
            self.undo(name)
        for directory in self._list():
            # The record of a take back that these files have left behind would only block /undo.
            if chosen and directory.name > chosen[-1] and takeback.is_record(directory):
                if any(
                    _state(_target(self.root_path, entry["path"], entry.get("folder"), True))
                    != entry["after"]
                    for entry in self._entries_of(directory.name)
                ):
                    shutil.rmtree(directory, ignore_errors=True)
        return sorted(state)

    def _refuse_locked(self, directory: Path) -> None:
        """Undo writes files back; none may be in a folder of never_write. Checked before any write."""
        from anka.private_files import never_written

        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        for entry in manifest["files"]:
            if entry.get("folder"):
                refused = never_written(Path(entry["folder"]), entry["path"].partition(":")[2])
            else:
                refused = never_written(self.root_path, entry["path"])
            if refused:
                raise RuntimeError(
                    t(
                        "{path} is in a folder that is never written to; undo it by hand",
                        path=entry["path"],
                    )
                )

    def undo(self, checkpoint_id: Optional[str] = None) -> Dict[str, Any]:
        """Revert one checkpoint (the latest by default) unless files changed since."""
        available = self._list()
        if checkpoint_id is None:
            if not available:
                raise RuntimeError(t("There is nothing to undo in this workspace"))
            directory = available[-1]
        else:
            directory = self._path(checkpoint_id)
            if directory not in available:
                raise RuntimeError(
                    t("Unknown checkpoint: {checkpoint_id}", checkpoint_id=checkpoint_id)
                )
        self._refuse_locked(directory)
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        takeback.taken_ok(directory, self.directory)

        waiting = []
        for entry in manifest["files"]:
            path = _target(self.root_path, entry["path"], entry.get("folder"), True)
            current = _state(path)
            if entry.get("mixed"):
                raise RuntimeError(
                    t(
                        "{path} was also changed by someone else during the task; undo it manually",
                        path=entry["path"],
                    )
                )
            if current == _before(entry, directory) and (
                entry["blob"] is None or _mode_now(path) == entry["mode"]
            ):
                continue  # Never written, or put back by an undo that was interrupted.
            if current != entry["after"]:
                raise RuntimeError(
                    t("{path} changed after the task; undo it manually", path=entry["path"])
                )
            if entry["blob"] and not (directory / entry["blob"]).is_file():
                raise RuntimeError(t("The old content of {path} is gone", path=entry["path"]))
            waiting.append((path, entry))
        for path, entry in waiting:
            if entry["blob"] is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                put_back(directory / entry["blob"], path, entry["mode"])
        for name in takeback.restore_taken(directory, self.directory):
            why.mark_back(self.root_path, name)
        shutil.rmtree(directory, ignore_errors=True)
        why.mark_undone(self.root_path, directory.name)
        return manifest

    def last_change(self) -> Optional[Dict[str, Any]]:
        """The files of the latest checkpoint, with their hunks, for taking back one of them."""
        listed = self._list()
        if not listed:
            return None
        directory = listed[-1]
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        files = []
        for entry in manifest["files"]:
            path = _target(self.root_path, entry["path"], entry.get("folder"))
            item: Dict[str, Any] = {"path": entry["path"], "state": "ok", "hunks": []}
            if entry.get("mixed"):
                item["state"] = "mixed"
            elif _state(path) != entry["after"]:
                item["state"] = "changed"
            else:
                try:
                    old, new = _text_of(entry, directory), _text_now(path)
                except (OSError, UnicodeDecodeError):
                    item["state"] = "binary"
                else:
                    item["hunks"] = [_hunk_view(old, new, span) for span in hunks_of(old, new)]
            files.append(item)
        return {"id": directory.name, "description": manifest["description"], "files": files}

    def take_back(self, relative: str, hunk: Optional[int] = None) -> List[str]:
        """Take back one file, or one hunk of it, of the latest checkpoint; refuse if it changed since.

        Return the paths that changed. A file taken back whole leaves the checkpoint, and so does
        a file whose last hunk was taken back.
        """
        listed = self._list()
        if not listed:
            raise RuntimeError(t("There is nothing to take back in this workspace"))
        directory = listed[-1]
        if takeback.is_record(directory):
            raise RuntimeError(t("A request that was taken back comes back whole, with undo"))
        manifest_path = directory / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entry = next((item for item in manifest["files"] if item["path"] == relative), None)
        if entry is None:
            raise RuntimeError(t("{path} is not part of the last change", path=relative))
        if entry.get("mixed"):
            raise RuntimeError(
                t("{path} was also changed by someone else during the task", path=relative)
            )
        path = _target(self.root_path, relative, entry.get("folder"))
        if _state(path) != entry["after"]:
            raise RuntimeError(
                t("{path} changed after the task, so it is not taken back here", path=relative)
            )
        if hunk is None:
            if entry["blob"] and not (directory / entry["blob"]).is_file():
                raise RuntimeError(t("The old content of {path} is gone", path=relative))
            if entry["blob"] is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                put_back(directory / entry["blob"], path, entry["mode"])
            manifest["files"].remove(entry)
        else:
            old, new = _text_of(entry, directory), _text_now(path)
            spans = hunks_of(old, new)
            if not 0 <= hunk < len(spans):
                raise RuntimeError(t("{path} has no part {number}", path=relative, number=hunk))
            i1, i2, j1, j2 = spans[hunk]
            old_lines, new_lines = old.splitlines(keepends=True), new.splitlines(keepends=True)
            merged = "".join(new_lines[:j1] + old_lines[i1:i2] + new_lines[j2:])
            atomic_write(path, merged.encode("utf-8"))
            path.chmod(entry["mode"])
            entry["after"] = digest(path)
            if entry["after"] == _before(entry, directory):
                manifest["files"].remove(entry)
        if not manifest["files"]:
            shutil.rmtree(directory, ignore_errors=True)
            why.mark_undone(self.root_path, directory.name)
        else:
            atomic_write(manifest_path, json.dumps(manifest).encode("utf-8"))
        return [relative]

    def before_from(
        self, start: str
    ) -> Tuple[Dict[str, Tuple[Optional[bytes], int]], List[str], List[str]]:
        """What the files held before the first change of the checkpoints from ``start`` on.

        Read from the checkpoints only; nothing is written. Return the content and mode of each
        changed file (None: it did not exist); the paths changed since ``start`` that no longer match
        what the checkpoints left; and the paths changed before ``start`` by hand or by a command, which
        cannot be told apart from the state before the request.
        """
        if any(name >= start for name in _forgotten(self.directory)):
            raise RuntimeError(t(FORGOTTEN))
        first: Dict[str, Tuple[Dict[str, Any], Path]] = {}
        last: Dict[str, Dict[str, Any]] = {}
        since: Set[str] = set()
        for directory in self._list():
            manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            if manifest.get("takeback"):
                continue  # The requests themselves already read as if the taken one never was.
            later = directory.name >= start
            for entry in manifest["files"]:
                relative = entry["path"]
                # A break between two checkpoints before the request says nothing about it.
                if (
                    later
                    and relative in last
                    and last[relative]["after"] != _before(entry, directory)
                ):
                    since.add(relative)
                if later and entry.get("mixed"):
                    since.add(relative)
                if later and relative not in first:
                    first[relative] = (entry, directory)
                last[relative] = entry
        earlier: Set[str] = set()
        found: Dict[str, Tuple[Optional[bytes], int]] = {}
        for relative, entry in last.items():
            path = _target(self.root_path, relative, entry.get("folder"))
            if _state(path) != entry["after"]:
                (since if relative in first else earlier).add(relative)
        for relative, (entry, directory) in first.items():
            if relative in since:
                continue
            if entry["blob"] is None:
                found[relative] = (None, 0)
            elif (directory / entry["blob"]).is_file():
                found[relative] = ((directory / entry["blob"]).read_bytes(), entry["mode"])
            else:
                since.add(relative)
        for relative in since:
            found.pop(relative, None)
        return found, sorted(since), sorted(earlier - since)

    def written(self, checkpoint_id: str) -> Dict[str, Optional[str]]:
        """Return the hash of each file as the checkpoint's changes left it."""
        return {entry["path"]: entry["after"] for entry in self._entries_of(checkpoint_id)}

    def real_paths(self, checkpoint_id: Optional[str] = None) -> List[Path]:
        """The real files of a checkpoint (the latest by default) that lie in folders outside the project."""
        listed = self._list()
        if not listed:
            return []
        directory = listed[-1] if checkpoint_id is None else self._path(checkpoint_id)
        return [
            Path(entry["folder"]) / entry["path"].partition(":")[2]
            for entry in self._entries_of(directory.name)
            if entry.get("folder")
        ]

    def _entries_of(self, checkpoint_id: str) -> List[Dict[str, Any]]:
        manifest = self._path(checkpoint_id) / "manifest.json"
        return json.loads(manifest.read_text(encoding="utf-8"))["files"]

    def files_of(self, checkpoint_id: str) -> List[str]:
        """The paths a checkpoint changed; none when it is gone or cannot be read."""
        try:
            return [entry["path"] for entry in self._entries_of(checkpoint_id)]
        except (OSError, ValueError, KeyError, RuntimeError):
            return []

    def restore_files(self, checkpoint_id: str) -> Tuple[List[str], List[str]]:
        """Put back each file of a checkpoint that still holds what its request left; name the others.

        A file that was changed since, or by someone else in between, is left alone and named.
        The record stays when some file was left, so that its old content is not lost.
        Return the restored paths and the left ones.
        """
        directory = self._path(checkpoint_id)
        if not (directory / "manifest.json").is_file():
            return [], []
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        restored: List[str] = []
        left: List[str] = []
        for entry in manifest["files"]:
            path = _target(self.root_path, entry["path"], entry.get("folder"), True)
            current, before = _state(path), _before(entry, directory)
            if current == before and (entry["blob"] is None or _mode_now(path) == entry["mode"]):
                continue  # Already as before the request.
            if entry.get("mixed") or current != entry["after"]:
                left.append(entry["path"])
                continue
            if entry["blob"] is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                put_back(directory / entry["blob"], path, entry["mode"])
            restored.append(entry["path"])
        if not left:
            shutil.rmtree(directory, ignore_errors=True)
        return restored, left

    def _path(self, checkpoint_id: str) -> Path:
        if not re.fullmatch(r"[0-9]+-[0-9a-f]+", checkpoint_id):
            raise RuntimeError(
                t("Invalid checkpoint id: {checkpoint_id}", checkpoint_id=repr(checkpoint_id))
            )
        return self.directory / checkpoint_id

    def _list(self) -> List[Path]:
        if not self.directory.is_dir():
            return []
        return sorted(
            path for path in self.directory.iterdir() if (path / "manifest.json").is_file()
        )


_last_moment = 0


def _moment() -> int:
    """The time for a name, always later than the one before.

    The clock of Windows stands still for some milliseconds, and two requests with the same time
    would be sorted by chance: undo would then take back the wrong one first.
    """
    global _last_moment
    _last_moment = max(time.time_ns(), _last_moment + 1)
    return _last_moment


def _state(path: Path) -> Optional[str]:
    """Return the hash of a file, or None when nothing is there."""
    if path.is_file():
        return digest(path)
    return "a folder" if path.exists() else None


def _mode_now(path: Path) -> int:
    return path.stat().st_mode & 0o777 if path.is_file() else 0


def _mode_moved(entry: Dict[str, Any]) -> bool:
    """Whether the permission of a file changed in the turn, which its content does not show."""
    return "after_mode" in entry and entry["after_mode"] != entry.get("mode")


def _before(entry: Dict[str, Any], directory: Path) -> Optional[str]:
    """Return the hash of the old content, which older versions did not write down."""
    if entry["blob"] is None:
        return None
    if "before" in entry:
        return str(entry["before"])
    return digest(directory / entry["blob"])


class RollingCheckpoint:
    """Everything one agent turn changed, undone as a whole.

    The first content seen for a path is the one restored. The manifest is
    rewritten after each step, so an interrupted turn can be undone as well.
    """

    def __init__(self, store: CheckpointStore, description: str, task: str = "") -> None:
        self.store = store
        self.description = description
        self.task = task
        self.id = f"{_moment():020d}-{uuid.uuid4().hex[:6]}"
        self.directory = store.directory / self.id
        # Without the content of large files, which only the disk holds.
        self.before: Dict[str, Optional[bytes]] = {}
        self.after: Dict[str, Optional[bytes]] = {}
        self._entries: Dict[str, Dict[str, Any]] = {}
        self._created_folders: List[Path] = []

    @property
    def changed(self) -> List[str]:
        """Paths whose content differs from the start of the turn."""
        return [
            path
            for path, entry in self._entries.items()
            if entry["before"] != entry["after"] or _mode_moved(entry)
        ]

    @property
    def mixed(self) -> List[str]:
        """Paths that someone else saved in between, so that they hold more than the turn's work."""
        return [path for path, entry in self._entries.items() if entry.get("mixed")]

    @property
    def readable(self) -> List[str]:
        """Changed paths whose old and new content is at hand in ``before`` and ``after``."""
        return [path for path in self.changed if path in self.before and path in self.after]

    def record(
        self,
        relative: str,
        before: Content,
        after: Content,
        mode: int = 0o644,
        *,
        save: bool = True,
        folder: Optional[str] = None,
    ) -> None:
        """Note a change; None stands for "does not exist", and a path for large content.

        Without ``save``, the caller does that once after many changes.
        """
        new_state = digest(after)
        if relative not in self._entries:
            entry: Dict[str, Any] = {"path": relative, "blob": None, "before": digest(before)}
            if folder:
                entry["folder"] = (
                    folder  # The real folder of "alias:path"; the project's own have none.
                )
            if before is not None:
                self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                kind = "large" if isinstance(before, Path) else "blob"
                entry.update(blob=f"{len(self._entries)}.{kind}", mode=mode)
                self._keep(before, self.directory / entry["blob"])
            # Only now, or a full disk would leave half a record behind.
            if not isinstance(before, Path):
                self.before[relative] = before
            self._entries[relative] = entry
        elif before is not None and digest(before) != self._entries[relative]["after"]:
            # Someone else saved the file in between; an undo would throw that work away.
            self._entries[relative]["mixed"] = True
        if isinstance(after, Path):
            self.after.pop(relative, None)
        else:
            self.after[relative] = after
        self._entries[relative]["after"] = new_state
        if save:
            self.save()

    @staticmethod
    def _keep(content: Union[bytes, Path], blob: Path) -> None:
        blob.unlink(missing_ok=True)
        if isinstance(content, Path):
            copy_file(content, blob)
            return
        try:
            blob.write_bytes(content)
            blob.chmod(0o600)
        except OSError:
            blob.unlink(missing_ok=True)
            raise

    def set_mode(self, relative: str, mode: int) -> None:
        """Change only the permission of a file, the executable bit included, after recording it."""
        path = _target(
            self.store.root_path, relative, self._entries.get(relative, {}).get("folder")
        )
        current = path.stat().st_mode & 0o777
        if current == mode:
            return
        content = path.read_bytes()
        self.record(relative, content, content, current)
        self._entries[relative]["after_mode"] = mode
        self.save()
        path.chmod(mode)

    def write(
        self,
        relative: str,
        content: Optional[bytes],
        new_mode: int = 0o644,
        kept_test: bool = False,
        folder: Optional[str] = None,
    ) -> None:
        """Change one file (None deletes it) after recording what it held.

        folder: the real folder when the path is "alias:path" of a folder the user let Anka change.
        """
        path = _target(self.store.root_path, relative, folder, kept_test)
        exists = path.is_file()
        before = path.read_bytes() if exists else None
        mode = path.stat().st_mode & 0o777 if exists else new_mode
        known, earlier = relative in self._entries, self.after.get(relative)
        entry = dict(self._entries.get(relative, {}))
        self.record(relative, before, content, mode, folder=folder)
        try:
            self._put(path, content, mode)
        except OSError:
            if (path.read_bytes() if path.is_file() else None) == before:
                # Nothing happened, and nothing must stand in the way of an undo.
                del self._entries[relative], self.after[relative]
                if known:
                    self._entries[relative] = entry
                    if earlier is not None or entry["after"] is None:
                        self.after[relative] = earlier
                else:
                    del self.before[relative]
                self.save()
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
            path = _target(
                self.store.root_path, relative, self._entries.get(relative, {}).get("folder")
            )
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

    def save(self) -> None:
        """Write down what was recorded, so that it can be undone."""
        changed = self.changed
        if not changed:
            (self.directory / "manifest.json").unlink(missing_ok=True)
            return
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        manifest = {
            "description": self.description,
            "files": [self._entries[path] for path in changed],
        }
        if self.task:  # Lets a worker that was killed find, and take back, its own change.
            manifest["task"] = self.task
        atomic_write(self.directory / "manifest.json", json.dumps(manifest).encode("utf-8"))

    def finish(self) -> None:
        """Drop an empty checkpoint and make room for new ones."""
        if not self.changed:
            shutil.rmtree(self.directory, ignore_errors=True)
        self.store.prune()
        if any(str(entry["blob"]).endswith(".large") for entry in self._entries.values()):
            self.store.prune_large(self.id)


def hunks_of(old: str, new: str) -> List[Tuple[int, int, int, int]]:
    """The changed parts of a text, as line ranges (old start, old end, new start, new end)."""
    before, after = old.splitlines(keepends=True), new.splitlines(keepends=True)
    groups = SequenceMatcher(None, before, after, autojunk=False).get_grouped_opcodes(0)
    return [(group[0][1], group[-1][2], group[0][3], group[-1][4]) for group in groups]


def _text_of(entry: Dict[str, Any], directory: Path) -> str:
    """The text a file had before the task; a file that did not exist is empty."""
    return (directory / entry["blob"]).read_bytes().decode("utf-8") if entry["blob"] else ""


def _text_now(path: Path) -> str:
    return path.read_bytes().decode("utf-8") if path.is_file() else ""


def _hunk_view(old: str, new: str, span: Tuple[int, int, int, int]) -> Dict[str, Any]:
    i1, i2, j1, j2 = span
    lines = [
        {"kind": "-", "old": number + 1, "new": None, "text": text.rstrip("\r\n")}
        for number, text in enumerate(old.splitlines()[i1:i2], start=i1)
    ]
    lines += [
        {"kind": "+", "old": None, "new": number + 1, "text": text.rstrip("\r\n")}
        for number, text in enumerate(new.splitlines()[j1:j2], start=j1)
    ]
    after = new.splitlines()
    return {
        "added": j2 - j1,
        "removed": i2 - i1,
        "lines": lines,
        # The lines around the part in the file as it is, for a comment on a removed line.
        "before": after[j1 - 1].rstrip("\r\n") if j1 > 0 else None,
        "after": after[j2].rstrip("\r\n") if j2 < len(after) else None,
    }


def _forget(directory: Path) -> None:
    """Delete a checkpoint, and remember that it was not undone."""
    listed = directory.parent / "forgotten"
    try:
        names = listed.read_text(encoding="utf-8").split() if listed.is_file() else []
        atomic_write(listed, "\n".join([*names, directory.name][-MAX_FORGOTTEN:]).encode("utf-8"))
    except OSError:
        pass  # On a full disk, making room matters more.
    shutil.rmtree(directory, ignore_errors=True)


def _forgotten(directory: Path) -> Set[str]:
    try:
        return set((directory / "forgotten").read_text(encoding="utf-8").split())
    except OSError:
        return set()
