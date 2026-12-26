# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Bringing back what the last /undo took, as long as the files are as the undo left them."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List

from anka.cli.language import t
from anka.execution import takeback, why
from anka.execution.checkpoint import CheckpointStore, _before, _mode_now, _state
from anka.execution.copies import copy_file, put_back
from anka.workspace import resolve_workspace_path

# The one undone checkpoint that /redo may bring back; an undo replaces it.
SLOT = "last"
NOTES = "redo.json"


def _link_or_copy(source: str, target: str) -> None:
    """Keep a restore point's blob with a link, which costs no space; a copy where that fails."""
    try:
        os.link(source, target)
    except OSError:
        copy_file(Path(source), Path(target))


class Redo:
    """The last undo, kept beside the restore points so that /redo can put it back."""

    def __init__(self, store: CheckpointStore) -> None:
        self.store = store
        self.folder = store.directory / "redo"

    def undo(self) -> Dict[str, Any]:
        """Undo the latest restore point like ``CheckpointStore.undo``, and keep it for /redo."""
        available = self.store._list()
        if not available:
            raise RuntimeError(t("There is nothing to undo in this workspace"))
        directory = available[-1]
        if takeback.is_record(directory):
            # It moved requests out of the list; /undo N does that again, a slot cannot.
            self._drop()
            return self.store.undo(directory.name)
        staging = self.folder / f"{SLOT}.staging"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            shutil.copytree(directory, staging / "checkpoint", copy_function=_link_or_copy)
            manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            files: List[Dict[str, Any]] = []
            for number, entry in enumerate(manifest["files"]):
                path = resolve_workspace_path(self.store.root_path, entry["path"], kept_test=True)
                after = None
                if path.is_file() and not entry.get("mixed"):
                    after = f"after-{number}"
                    copy_file(path, staging / after)  # A copy: the workspace file keeps changing.
                files.append(
                    {
                        "path": entry["path"],
                        "after_blob": after,
                        "after_mode": _mode_now(path) if after else 0,
                        "after": entry["after"],
                    }
                )
            (staging / NOTES).write_text(
                json.dumps({"checkpoint": directory.name, "files": files}), encoding="utf-8"
            )
            result = self.store.undo(directory.name)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        shutil.rmtree(self.folder / SLOT, ignore_errors=True)
        os.replace(staging, self.folder / SLOT)  # Only now is there something to redo.
        return result

    def redo(self) -> Dict[str, Any]:
        """Put back what the last undo took; all of it or none of it."""
        slot = self.folder / SLOT
        notes = slot / NOTES
        if not notes.is_file():
            raise RuntimeError(t("There is nothing to redo"))
        meta = json.loads(notes.read_text(encoding="utf-8"))
        name = meta["checkpoint"]
        if any(path.name > name for path in self.store._list()):
            self._drop()
            raise RuntimeError(t("A later change was made, so there is nothing to redo"))
        checkpoint = slot / "checkpoint"
        manifest = json.loads((checkpoint / "manifest.json").read_text(encoding="utf-8"))
        before = {entry["path"]: entry for entry in manifest["files"]}
        waiting = []
        for item in meta["files"]:
            entry = before[item["path"]]
            path = resolve_workspace_path(self.store.root_path, item["path"], kept_test=True)
            current = _state(path)
            if current == item["after"]:
                continue  # Put back by a redo that was interrupted.
            if current != _before(entry, checkpoint):
                self._drop()
                raise RuntimeError(
                    t("{path} changed after the undo; redo it manually", path=item["path"])
                )
            waiting.append((path, item))
        for path, item in waiting:
            if item["after_blob"] is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                put_back(slot / item["after_blob"], path, item["after_mode"])
        # The restore point is back, so that /undo takes this change back again.
        target = self.store.directory / meta["checkpoint"]
        shutil.rmtree(target, ignore_errors=True)
        os.replace(checkpoint, target)
        shutil.rmtree(slot, ignore_errors=True)
        why.mark_back(self.store.root_path, name)
        return manifest

    def _drop(self) -> None:
        shutil.rmtree(self.folder / SLOT, ignore_errors=True)
