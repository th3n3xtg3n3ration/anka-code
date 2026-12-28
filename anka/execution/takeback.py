# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Take back one earlier request and keep the later ones.

Request 1 is the latest, as in the list of ``/undo list``. For every file the request changed,
the content before the request is merged with the file as it is now: the later requests'
changes stay, and the request's own changes are removed. Nothing is written unless every file
merges cleanly. The later requests' stored content is then moved on, so that undoing them
still works afterwards.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from difflib import SequenceMatcher, unified_diff
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple

if TYPE_CHECKING:
    from anka.execution.checkpoint import CheckpointStore

from anka.cli.language import t
from anka.execution import why
from anka.execution.copies import copy_file, digest, put_back
from anka.workspace import atomic_write, resolve_workspace_path

# Larger files are not merged here: the whole text is read and compared line by line.
MAX_BYTES = 5_000_000
OVERVIEW = 10


class Refused(RuntimeError):
    """The request cannot be taken back cleanly; nothing has been written."""


class Clash(Refused):
    """A line that a later request changed too: taking back the request alone would undo that as well."""

    def __init__(
        self,
        message: str,
        path: str,
        line: int,
        number: int,
        request: str,
        name: str = "",
        difference: str = "",
    ) -> None:
        super().__init__(message)
        self.path = path
        self.line = line
        self.number = number  # The later request's number, 1 is the latest.
        self.request = request
        self.name = name  # The checkpoint of the request that was to go back.
        self.difference = difference  # What that request changed in the file.


@dataclass
class Step:
    """What one file becomes; ``final`` None means the file is removed."""

    relative: str
    ours: Optional[bytes]
    final: Optional[bytes]
    mode: int
    ours_mode: int

    @property
    def changed(self) -> bool:
        if self.final is None:
            return self.ours is not None
        return self.final != self.ours or self.mode != self.ours_mode


@dataclass
class Rewrite:
    """The stored content of a later request, moved on past the request taken back."""

    directory: Path
    relative: str
    blob: str
    before: bytes
    after: bytes

    @property
    def drop(self) -> bool:
        return self.before == self.after


@dataclass
class Plan:
    number: int
    name: str
    description: str
    steps: List[Step] = field(default_factory=list)
    rewrites: List[Rewrite] = field(default_factory=list)

    @property
    def writes(self) -> List[Step]:
        return [step for step in self.steps if step.changed]


@dataclass
class Row:
    """One line of ``/undo list``."""

    number: int
    description: str
    files: List[str]
    clean: bool
    reason: str


def plan(store: CheckpointStore, number: int) -> Plan:
    """Work out what taking back request ``number`` would do, without writing anything."""
    listed = _requests(store)
    if not 1 <= number <= len(listed):
        raise Refused(t("There is no request number {number}", number=number))
    index = len(listed) - number
    manifests = {directory: _manifest(directory) for directory in listed[index:]}
    directory = listed[index]
    target = manifests[directory]
    result = Plan(number=number, name=directory.name, description=target["description"])
    for entry in target["files"]:
        chain = []
        for later in listed[index + 1 :]:
            for other in manifests[later]["files"]:
                if other["path"] == entry["path"]:
                    chain.append((later, other, len(listed) - listed.index(later)))
        step, rewrites = _file_plan(store, directory, entry, chain, manifests)
        result.steps.append(step)
        result.rewrites.extend(rewrites)
    if not result.writes and not result.rewrites:
        raise Refused(t("Nothing to take back: those files already hold their content from before"))
    return result


def take_back(store: CheckpointStore, number: int, shown: Optional[Plan] = None) -> Plan:
    """Take back request ``number``; ``shown`` is the plan the user agreed to, if any.

    The takeback is a checkpoint of its own. It keeps the request's folder and the old copies of
    the later requests it moved on, so that ``undo`` of it brings all of that back. If a step
    fails, everything is put back at once.
    """
    current = plan(store, number)
    if shown is not None and _key(shown) != _key(current):
        raise Refused(t("The files changed while you were asked; nothing was written"))
    checkpoint = store.begin(t("Taken back: {request}", request=current.description))
    folder = checkpoint.directory
    groups = _groups(current.rewrites)
    try:
        if current.writes:
            for step in current.writes:
                checkpoint.record(step.relative, step.ours, step.final, step.ours_mode, save=False)
                if step.final is not None and step.mode != step.ours_mode:
                    checkpoint._entries[step.relative]["after_mode"] = step.mode
            checkpoint.save()
        else:  # Nothing on disk changes, but the record must still be there to undo.
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            record = {"description": checkpoint.description, "files": []}
            atomic_write(folder / "manifest.json", json.dumps(record).encode("utf-8"))
        # A record of what was done, not a request: later requests chain past it.
        marked = _manifest(folder)
        marked["takeback"] = True
        atomic_write(folder / "manifest.json", json.dumps(marked).encode("utf-8"))
        _keep_later(folder, groups)
        original = store.directory / current.name
        if original.is_dir():
            (folder / "taken").mkdir(parents=True, exist_ok=True, mode=0o700)
            os.replace(original, folder / "taken" / current.name)
        for step in current.writes:
            path = resolve_workspace_path(store.root_path, step.relative, kept_test=True)
            if step.final is None:
                path.unlink(missing_ok=True)
            else:
                checkpoint._put(path, step.final, step.mode)
        _move_later(groups)
    except BaseException as exc:
        try:
            restore_taken(folder, store.directory)
        except OSError as failed:
            # The request is still in the folder; nothing may be deleted before it is back.
            raise Refused(
                t(
                    "Could not take it back, and not all of it could be put back; it is kept in {path}",
                    path=str(folder),
                )
            ) from failed
        checkpoint.roll_back()
        if isinstance(exc, (OSError, RuntimeError)):
            raise Refused(
                t("Could not take it back, so everything was put back: {reason}", reason=str(exc))
            ) from exc
        raise
    why.mark_undone(store.root_path, current.name)
    if current.writes:
        checkpoint.finish()
    else:
        store.prune()
    return current


def taken_ok(folder: Path, base: Path) -> None:
    """Refuse to bring back a take-back when what it moved has been used since."""
    for name in _names(folder / "taken"):
        if (base / name).exists():
            raise Refused(
                t("The request taken back is in the list again, so it cannot be brought back")
            )
    for name in _copied(folder):
        current = base / name / "manifest.json"
        kept = folder / "rewritten" / name
        # As the take back left it, or not reached yet when Anka was ended in the middle.
        known = [(kept / item).read_bytes() for item in ("now.json", "manifest.json")]
        if current.is_file() and current.read_bytes() not in known:
            raise Refused(t("The requests after it changed since, so it cannot be brought back"))


def restore_taken(folder: Path, base: Path) -> List[str]:
    """Put back the request a take-back moved away, and the later requests as they were.

    Return the names of the requests that are back.
    """
    taken = _names(folder / "taken")
    for name in taken:
        os.replace(folder / "taken" / name, base / name)
    for name in _copied(folder):
        target = base / name
        if not target.is_dir():
            continue
        for item in (folder / "rewritten" / name).iterdir():
            if item.name != "now.json":
                mode = (
                    (target / item.name).stat().st_mode & 0o777
                    if (target / item.name).exists()
                    else 0o600
                )
                put_back(item, target / item.name, mode)
    return taken


def overview(store: CheckpointStore, limit: int = OVERVIEW) -> List[Row]:
    """The latest requests, and for each whether it comes out cleanly; nothing is written."""
    rows = []
    for number in range(1, min(limit, len(_requests(store))) + 1):
        try:
            current = plan(store, number)
        except Refused as exc:
            rows.append(
                Row(number, _request(store, number), _files(store, number), False, str(exc))
            )
            continue
        rows.append(Row(number, current.description, [s.relative for s in current.steps], True, ""))
    return rows


def describe(current: Plan) -> List[str]:
    """The plan as plain lines to show before it is agreed: each file, and its diff."""
    lines = []
    for step in current.steps:
        if not step.changed:
            continue
        if step.final is None:
            lines.append(t("Removed {path}", path=step.relative))
        elif step.ours is None:
            lines.append(t("Restored {path}", path=step.relative))
        else:
            lines.append(t("Changed {path}", path=step.relative))
        if step.final is None or step.ours is None:
            continue
        lines.extend(_diff(step))
    return lines


def _key(current: Plan) -> List[Any]:
    return [current.name, [(step.relative, step.final, step.mode) for step in current.writes]]


def _requests(store: CheckpointStore) -> List[Path]:
    """The requests that can be numbered, oldest first; take backs are records, not requests."""
    return [directory for directory in store._list() if not is_record(directory)]


def _request(store: CheckpointStore, number: int) -> str:
    listed = _requests(store)
    return _manifest(listed[len(listed) - number])["description"] if listed else ""


def _files(store: CheckpointStore, number: int) -> List[str]:
    listed = _requests(store)
    if not 1 <= number <= len(listed):
        return []
    return [entry["path"] for entry in _manifest(listed[len(listed) - number])["files"]]


def _difference(relative: str, before: Optional[bytes], after: Optional[bytes]) -> str:
    old, new = (
        (content or b"").decode("utf-8", "replace").splitlines() for content in (before, after)
    )
    lines = list(unified_diff(old, new, relative, relative, lineterm="", n=2))
    return "\n".join(lines[:200])


def is_record(directory: Path) -> bool:
    """Whether a checkpoint records a take back, and not a request."""
    return bool(_manifest(directory).get("takeback"))


def _manifest(directory: Path) -> Dict[str, Any]:
    return json.loads((directory / "manifest.json").read_text(encoding="utf-8"))


def _file_plan(
    store: CheckpointStore,
    directory: Path,
    entry: Dict[str, Any],
    chain: Sequence[Tuple[Path, Dict[str, Any], int]],
    manifests: Dict[Path, Dict[str, Any]],
) -> Tuple[Step, List[Rewrite]]:
    relative = entry["path"]
    path = resolve_workspace_path(store.root_path, relative, kept_test=True)
    if path.exists() and not path.is_file():
        raise Refused(t("{path} is not a file any more", path=relative))
    ours = _read(path, relative) if path.is_file() else None
    ours_mode = path.stat().st_mode & 0o777 if path.is_file() else 0
    moved = entry.get("after_mode", entry.get("mode", 0))
    if any(item.get("mixed") for item in [entry] + [other for _, other, _ in chain]):
        raise Refused(t("{path} was also changed by someone else during the task", path=relative))
    # The content before the request, and then after each later request that touched the file.
    first = _stored(directory, entry, relative)
    states: List[Optional[bytes]] = [first]
    last = entry["after"]
    for later, other, _ in chain:
        content = _stored(later, other, relative)
        if digest(content) != last:
            raise Refused(
                t(
                    "{path} was changed by hand between requests, so it cannot be taken back here",
                    path=relative,
                )
            )
        states.append(content)
        last = other["after"]
    if digest(ours) != last:
        if not chain and digest(ours) == digest(first):
            return Step(relative, ours, ours, ours_mode, ours_mode), []  # Already as before.
        raise Refused(
            t(
                "{path} changed after the request, by hand; it cannot be taken back here",
                path=relative,
            )
        )
    states.append(ours)
    final_mode = entry.get("mode", 0o644) if ours is None or ours_mode == moved else ours_mode
    if not chain:
        return Step(relative, ours, first, final_mode, ours_mode), []
    if any(content is None for content in states):
        raise Refused(
            t(
                "{path} was created or removed by this request and changed again later",
                path=relative,
            )
        )
    merged: List[bytes] = [first]
    for k in range(1, len(states) - 1):
        later, _, number = chain[k - 1]
        result, line = _merge(relative, states[k], merged[k - 1], states[k + 1])
        if line is not None:
            text = manifests[later]["description"]
            raise Clash(
                t(
                    "{path} line {line} was changed by request {number} ({request}), which this request also changed; undo that part by asking Anka in words",
                    path=relative,
                    line=line,
                    number=number,
                    request=text,
                ),
                relative,
                line,
                number,
                text,
                directory.name,
                _difference(relative, states[0], states[1]),
            )
        merged.append(result)
    rewrites = []
    for k in range(1, len(states) - 1):
        if merged[k - 1] == states[k] and merged[k] == states[k + 1]:
            continue
        later, other, _ = chain[k - 1]
        rewrites.append(Rewrite(later, relative, other["blob"], merged[k - 1], merged[k]))
    return Step(relative, ours, merged[-1], final_mode, ours_mode), rewrites


def _stored(directory: Path, entry: Dict[str, Any], relative: str) -> Optional[bytes]:
    if entry["blob"] is None:
        return None
    blob = directory / entry["blob"]
    if not blob.is_file():
        raise Refused(t("The old content of {path} is gone", path=relative))
    return _read(blob, relative)


def _read(path: Path, relative: str) -> bytes:
    if path.stat().st_size > MAX_BYTES:
        raise Refused(t("{path} is too large to take back by number", path=relative))
    return path.read_bytes()


def _merge(
    relative: str, base: bytes, ours: bytes, theirs: bytes
) -> Tuple[Optional[bytes], Optional[int]]:
    """Apply the change from ``base`` to ``theirs`` onto ``ours``; a line number when they clash."""
    try:
        old = base.decode("utf-8").splitlines(keepends=True)
        mine = ours.decode("utf-8").splitlines(keepends=True)
        new = theirs.decode("utf-8").splitlines(keepends=True)
    except UnicodeDecodeError as exc:
        raise Refused(
            t("{path} is not text, so a later change to it cannot be merged", path=relative)
        ) from exc
    wanted = _changes(old, new)
    kept = _changes(old, mine)
    for i1, i2, j1, _ in wanted:
        for k1, k2, _, _ in kept:
            if _clash(i1, i2, k1, k2):
                return None, j1 + 1
    result = list(mine)
    for i1, i2, j1, j2 in reversed(wanted):
        # What the changes before this part did to the position, and the part's own lines as they are.
        start = i1 + sum((m2 - m1) - (k2 - k1) for k1, k2, m1, m2 in kept if k2 <= i1)
        result[start : start + (i2 - i1)] = new[j1:j2]
    return "".join(result).encode("utf-8"), None


def _clash(a1: int, a2: int, b1: int, b2: int) -> bool:
    """Whether two changes touch the same lines; next to each other is not the same lines."""
    if a1 == a2 and b1 == b2:
        return a1 == b1  # Two insertions at one place have no order that is right.
    return a1 < b2 and b1 < a2


def _changes(old: List[str], new: List[str]) -> List[Tuple[int, int, int, int]]:
    matcher = SequenceMatcher(None, old, new, autojunk=False)
    return [(i1, i2, j1, j2) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"]


def _groups(rewrites: Sequence[Rewrite]) -> Dict[Path, List[Rewrite]]:
    grouped: Dict[Path, List[Rewrite]] = {}
    for rewrite in rewrites:
        grouped.setdefault(rewrite.directory, []).append(rewrite)
    return grouped


def _moved(directory: Path, items: Sequence[Rewrite]) -> Tuple[Dict[str, Any], List[Rewrite]]:
    """The manifest of a later request once the take-back has gone, and what it stores."""
    manifest = _manifest(directory)
    done = []
    for item in items:
        entry = next((e for e in manifest["files"] if e["path"] == item.relative), None)
        if entry is None:
            continue
        entry["before"] = digest(item.before)
        entry["after"] = digest(item.after)
        done.append(item)
    dropped = {item.relative for item in done if item.drop}
    manifest["files"] = [entry for entry in manifest["files"] if entry["path"] not in dropped]
    return manifest, done


def _keep_later(folder: Path, groups: Dict[Path, List[Rewrite]]) -> None:
    """Copy each later request as it is now, with the manifest it will have, before changing it."""
    for directory, items in groups.items():
        backup = folder / "rewritten" / directory.name
        backup.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in ["manifest.json", *(item.blob for item in items)]:
            copy_file(directory / name, backup / name)
        manifest, _ = _moved(directory, items)
        atomic_write(backup / "now.json", json.dumps(manifest).encode("utf-8"))


def _move_later(groups: Dict[Path, List[Rewrite]]) -> None:
    """Write the stored content of later requests on, past the request taken back."""
    for directory, items in groups.items():
        manifest, done = _moved(directory, items)
        for item in done:
            if item.drop:
                (directory / item.blob).unlink(missing_ok=True)
            else:
                atomic_write(directory / item.blob, item.before)
        if manifest["files"]:
            atomic_write(directory / "manifest.json", json.dumps(manifest).encode("utf-8"))
        else:
            (directory / "manifest.json").unlink(missing_ok=True)


def _names(folder: Path) -> List[str]:
    return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


def _copied(folder: Path) -> List[str]:
    """The later requests that were copied whole: now.json is written last. No request is moved
    on before all are copied, so a copy that was cut off is never needed, and never put back."""
    return [
        name
        for name in _names(folder / "rewritten")
        if (folder / "rewritten" / name / "now.json").is_file()
    ]


def _diff(step: Step) -> List[str]:
    try:
        old = (step.ours or b"").decode("utf-8").splitlines()
        new = step.final.decode("utf-8").splitlines() if step.final is not None else []
    except UnicodeDecodeError:
        return [t("(not text: the difference is not shown)")]
    return list(unified_diff(old, new, fromfile=step.relative, tofile=step.relative, lineterm=""))
