# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Another way: a conversation that goes on in a copy of the project, from before one request.

The copy is a Git worktree (anka/cli/worktree.py) whose files are those of the main folder just
before that request: the last commit plus the uncommitted state then. That state is rebuilt from the
checkpoints, which are only read; the main folder is never written while a copy is made or compared.
Keeping the second way writes its result into the main folder as one checkpoint, so Undo takes it
back, and it refuses, with nothing written, when a file no longer holds what the two ways left.
"""

from __future__ import annotations

import difflib
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from anka.agent.choices import from_dicts
from anka.cli import worktree as worktrees
from anka.cli.language import t
from anka.cli.worktree import WorktreeError
from anka.conversation.session import ConversationTurn, SessionManager
from anka.execution.checkpoint import CheckpointStore
from anka.execution.copies import digest
from anka.workspace import atomic_write, resolve_workspace_path

PREFIX = "way-"
RECORD = ".way.json"
BUILDING, READY = "building", "ready"
# A copy still being made is left alone for this long: another console may be making it.
STALE_SECONDS = 600.0

State = Dict[str, Optional[Tuple[bytes, int]]]  # Path -> content and mode; None when absent.


@dataclass
class Way:
    """One copy: its worktree, the main folder it came from, and the record of how it was made."""

    name: str
    path: Path  # The worktree itself.
    main: Path  # The top folder of the repository's main folder.
    record: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Side:
    """One way, as the comparison shows it."""

    files: List[str]
    added: int
    removed: int
    tests: str
    cost: float
    requests: int
    choices: List[str]
    request: str
    seconds: float


@dataclass
class Keep:
    """What bringing the second way into the main folder writes, and what stands in the way."""

    conflicts: List[str]
    writes: List[Tuple[str, Optional[bytes], int]]
    lines: List[str]


def _changed(root: Path, base: str) -> List[str]:
    """The paths that differ from the commit ``base``, committed since or not, untracked included."""
    listed = worktrees._git(root, "diff", "--name-only", "-z", "--no-renames", base, "--")
    if listed.returncode:
        raise WorktreeError(listed.stderr.strip() or t("Git failed"))
    return sorted({*(item for item in listed.stdout.split("\0") if item), *_status(root)})


def is_git(cwd: Path) -> bool:
    try:
        worktrees._repository(cwd)
    except WorktreeError:
        return False
    return True


def start_state(root: Path, checkpoint_id: str) -> Tuple[State, List[str]]:
    """The files that differ from the last commit, as they were before the request of a checkpoint.

    Every other file is as the commit has it, so it is not listed. A file that was absent maps to None.
    The paths that cannot be rebuilt keep their present content; the caller says so and asks.
    """
    before, since, earlier = CheckpointStore(root).before_from(checkpoint_id)
    state: State = {}
    for relative in sorted(set(_status(root)) | set(before)):
        if relative in before:
            data, mode = before[relative]
            state[relative] = None if data is None else (data, mode)
        elif not (root / relative).is_symlink():
            state[relative] = _file_entry(root, relative)
    return state, sorted(set(since) | set(earlier))


def record_of(root: Path) -> Path:
    """Where the record of a copy is kept: beside its worktree, in the data folder of Anka."""
    return root.parent / f"{root.name}{RECORD}"


def _read_record(root: Path) -> Optional[Dict[str, Any]]:
    path = record_of(root)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _write_record(root: Path, data: Dict[str, Any]) -> None:
    atomic_write(record_of(root), json.dumps(data, ensure_ascii=False).encode("utf-8"))


def way_of(cwd: Path) -> Optional[Way]:
    """The copy that the console is in, when it is one."""
    try:
        root = worktrees._repository(cwd)
    except WorktreeError:
        return None
    record = _read_record(root)
    if record is None or record.get("status") != READY:
        return None
    return Way(root.name, root, Path(record["main"]), record)


def make(cwd: Path, checkpoint_id: str, state: State) -> Way:
    """A worktree with a new name, at the last commit, holding ``state``; the main folder is not touched.

    The record is written first, so that a copy which a killed process leaves behind is known to be ours.
    """
    main = worktrees._repository(cwd)
    clear_abandoned(main)
    name = f"{PREFIX}{worktrees.generated_name()}"
    home = worktrees._home(main)
    home.mkdir(parents=True, exist_ok=True)
    record: Dict[str, Any] = {
        "status": BUILDING,
        "main": str(main),
        "checkpoint": checkpoint_id,
        "start": {},
        "created": time.time(),
    }
    _write_record(home / name, record)
    way = Way(name, home / name, main, record)
    try:
        session = worktrees.start(main, name)
        way.path = session.path
        _write_tree(session.path, state)
        record["start"] = {relative: _stamp(item) for relative, item in state.items()}
        _write_record(session.path, record)
    except BaseException:
        discard(way)
        raise
    return way


def _write_tree(path: Path, state: State) -> None:
    """Make the listed files of the copy hold ``state``; a file that is None is removed.

    The copy is a checkout of the commit, so the other files already hold what the request had. A file
    is never written through a link.
    """
    for relative, item in state.items():
        target = path / relative
        if item is None:
            if target.is_symlink() or target.is_file():
                target.unlink()
            continue
        data, mode = item
        if target.is_symlink():
            target.unlink()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if os.name != "nt":
            target.chmod(mode)


def discard(way: Way) -> None:
    """Take a copy away that no console was opened in: its worktree, its branch and its record.

    Git is told to remove it with its changes: they are the state that ``make`` put there, not work.
    """
    if way.path.exists():
        try:
            tip = worktrees._done(way.path, "rev-parse", "HEAD")
            worktrees._done(way.main, "worktree", "remove", "--force", str(way.path))
            branch = f"refs/heads/{worktrees.BRANCH_PREFIX}{way.name}"
            worktrees._done(way.main, "update-ref", "-d", branch, tip)
        except WorktreeError:
            return  # The record stays, so that the next sweep finds it.
    worktrees._base_file(way.path).unlink(missing_ok=True)
    record_of(way.path).unlink(missing_ok=True)


def clear_abandoned(main: Path) -> None:
    """Remove copies that a process left half made, with the conversation started for them.

    Only a folder with a record of Anka's own is touched: a worktree the user made, whatever its name,
    has no such record and stays as it is.
    """
    home = worktrees._home(main)
    if not home.is_dir():
        return
    listed = {path.name: path for name, _branch, path, _changed in worktrees.listing(main)}
    for record_file in sorted(home.glob(f"{PREFIX}*{RECORD}")):
        name = record_file.name[: -len(RECORD)]
        try:
            record = json.loads(record_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # Not one we can read: left as it is.
        if record.get("main") != str(main):
            continue
        if record.get("status") == READY:
            if name not in listed:  # Its worktree was removed; nothing is left to compare.
                record_file.unlink(missing_ok=True)
            continue
        if time.time() - record.get("created", 0.0) < STALE_SECONDS:
            continue  # Another console may be making it right now.
        if record.get("session"):
            manager = SessionManager()
            (manager.storage_dir / f"{record['session']}.json").unlink(missing_ok=True)
            _rmtree(manager.session_folder(record["session"]))
        if name in listed:
            discard(Way(name, listed[name], main, record))
        else:
            record_file.unlink(missing_ok=True)  # Killed before the worktree was made.


def _rmtree(folder: Path) -> None:
    import shutil

    shutil.rmtree(folder, ignore_errors=True)


def finish(way: Way, agent: Any, index: int, request: str) -> Way:
    """Give the copy its conversation, from before the request, and mark the copy ready."""
    session_id = f"session-{uuid.uuid4().hex[:8]}"
    origin = agent.sessions.get_or_create_session().session_id
    way.record.update(session=session_id, request=request, origin=origin)
    _write_record(way.path, way.record)
    copy = agent.copy_before(index, str(way.path), session_id)
    way.record.update(status=READY, point_turns=len(copy.turns))
    _write_record(way.path, way.record)
    return way


def _lines_of(data: Optional[bytes]) -> List[str]:
    if data is None:
        return []
    try:
        return data.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return []  # Binary files count as files, not as lines.


def _line_counts(old: Optional[bytes], new: Optional[bytes]) -> Tuple[int, int]:
    before, after = _lines_of(old), _lines_of(new)
    added = removed = 0
    for code, i1, i2, j1, j2 in difflib.SequenceMatcher(
        None, before, after, autojunk=False
    ).get_opcodes():
        if code != "equal":
            added, removed = added + (j2 - j1), removed + (i2 - i1)
    return added, removed


def _mode(path: Path) -> int:
    return path.stat().st_mode & 0o777 if os.name != "nt" else 0o644


def _current(root: Path, relative: str) -> Optional[bytes]:
    path = resolve_workspace_path(root, relative)
    return path.read_bytes() if path.is_file() else None


def copy_changes(way: Way) -> Dict[str, Tuple[Optional[bytes], int]]:
    """What the copy changed since it was made: path to new content and mode; None when deleted.

    Only the paths that the record lists, and those that differ from the commit now, can have changed:
    a file in neither was as the commit has it when the copy was made, and it is still so.
    """
    start: Dict[str, List[Any]] = way.record["start"]
    changed: Dict[str, Tuple[Optional[bytes], int]] = {}
    for relative in sorted(set(start) | set(_changed(way.path, _base(way)))):
        if (way.path / relative).is_symlink():
            continue  # Links are not part of a way.
        entry = _file_entry(way.path, relative)
        if relative in start:
            if _same(_stamp(entry), start[relative]):
                continue
        elif _as_committed(way, relative, entry):
            continue  # Committed and taken back, or only listed because of its line ends.
        changed[relative] = entry if entry is not None else (None, 0)
    return changed


def main_changes(way: Way) -> Tuple[Dict[str, Tuple[Optional[bytes], int]], List[str]]:
    """What the first way changed in the main folder since the request, as it was before it; and the
    files it changed that no longer hold what it left."""
    found, since, _earlier = CheckpointStore(way.main).before_from(way.record["checkpoint"])
    return found, since


def _turns_of(session_id: str) -> List[ConversationTurn]:
    return SessionManager().get_or_create_session(session_id).turns


def _span(turns: List[ConversationTurn]) -> float:
    if len(turns) < 2:
        return 0.0
    first = datetime.fromisoformat(turns[0].timestamp)
    last = datetime.fromisoformat(turns[-1].timestamp)
    return max(0.0, (last - first).total_seconds())


def compare(way: Way, check: Callable[[Path], str]) -> Tuple[Side, Side]:
    """The first way (in the main folder) and the second (the copy), side by side. Nothing is changed.

    ``check`` runs the project's tests in a folder and says "passed", "failed" or "not run".
    """
    before, _unknown = main_changes(way)
    first_added = first_removed = 0
    for relative, (old, _mode) in before.items():
        added, removed = _line_counts(old, _current(way.main, relative))
        first_added, first_removed = first_added + added, first_removed + removed
    second = copy_changes(way)
    second_added = second_removed = 0
    for relative, (data, _mode) in second.items():
        old = before[relative][0] if relative in before else _current(way.main, relative)
        added, removed = _line_counts(old, data)
        second_added, second_removed = second_added + added, second_removed + removed
    point = way.record.get("point_turns", 0)
    origin_new = _turns_of(way.record["origin"])[point:]
    copy_new = _turns_of(way.record["session"])[point:]
    first = Side(
        files=sorted(before),
        added=first_added,
        removed=first_removed,
        tests=check(way.main),
        cost=sum(turn.cost_usd for turn in origin_new),
        requests=len(origin_new),
        choices=_choices(origin_new),
        request=way.record.get("request", ""),
        seconds=_span(origin_new),
    )
    other = Side(
        files=sorted(second),
        added=second_added,
        removed=second_removed,
        tests=check(way.path),
        cost=sum(turn.cost_usd for turn in copy_new),
        requests=len(copy_new),
        choices=_choices(copy_new),
        request=copy_new[-1].user_prompt if copy_new else "",
        seconds=_span(copy_new),
    )
    return first, other


def _choices(turns: List[ConversationTurn]) -> List[str]:
    found: List[str] = []
    for turn in turns:
        found += [choice.chosen for choice in from_dicts(turn.choices)]
    return found


MAX_DIFF_LINES = 60  # Per file, in the approval: the whole change is in the files themselves.


def plan_keep(way: Way) -> Keep:
    """What bringing the copy's result into the main folder would write. Nothing is written here.

    A file that the first way changed takes the copy's content, or its content from before the
    request when the copy did not change it. Another file that the copy changed must still hold what
    the copy started from; if not, it is a conflict and nothing is brought in.
    """
    before, unknown = main_changes(way)
    changed = copy_changes(way)
    start = way.record["start"]
    conflicts = list(unknown)
    writes: List[Tuple[str, Optional[bytes], int]] = []
    lines: List[str] = []
    back: List[str] = []
    for relative in sorted(set(before) | set(changed)):
        if relative in changed:
            data, mode = changed[relative]
            if relative not in before:
                present = _file_entry(way.main, relative)
                if relative in start:
                    kept = _same(_stamp(present), start[relative])
                else:
                    kept = _as_committed(way, relative, present)
                if not kept:
                    conflicts.append(relative)
                    continue
        else:
            data, mode = before[relative]
            back.append(relative)
        now = _file_entry(way.main, relative)
        if now == (None if data is None else (data, mode)):
            continue
        writes.append((relative, data, mode))
        lines += _diff_lines(relative, None if now is None else now[0], data)
    # Work of the first way that the second does not have goes: that is said, not only shown.
    back = [relative for relative in back if any(relative == item[0] for item in writes)]
    if back:
        note = t("Put back to what they were before that request: {files}", files=", ".join(back))
        lines.append(note)
    return Keep(sorted(set(conflicts)), writes, lines)


def _is_text(data: Optional[bytes]) -> bool:
    try:
        (data or b"").decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _diff_lines(relative: str, old: Optional[bytes], new: Optional[bytes]) -> List[str]:
    if not (_is_text(old) and _is_text(new)):
        return [f"{relative}: {t('a file that is not text')}"]
    added, removed = _line_counts(old, new)
    body = list(
        difflib.unified_diff(_lines_of(old), _lines_of(new), relative, relative, lineterm="", n=2)
    )[2:]
    cut = len(body) - MAX_DIFF_LINES
    more = [t("… {count} more lines", count=cut)] if cut > 0 else []
    return [f"{relative}: +{added} -{removed}", *body[:MAX_DIFF_LINES], *more]


def show(keep: Keep) -> List[str]:
    """The approval's text: each file with its change."""
    return keep.lines


def describe(name: str, first: Side, other: Side) -> List[str]:
    """The comparison as a table: what each way did, with no verdict."""
    rows = [
        (t("Request"), _short(first.request), _short(other.request) or t("not sent yet")),
        (t("Files changed"), str(len(first.files)), str(len(other.files))),
        (t("Lines"), f"+{first.added} -{first.removed}", f"+{other.added} -{other.removed}"),
        (t("Tests"), first.tests, other.tests),
        (t("Cost"), f"${first.cost:.4f}", f"${other.cost:.4f}"),
        (t("Requests"), str(first.requests), str(other.requests)),
        (t("Time"), f"{round(first.seconds)} s", f"{round(other.seconds)} s"),
        (t("Choices"), ", ".join(first.choices) or "-", ", ".join(other.choices) or "-"),
    ]
    label = max(len(row[0]) for row in rows)
    left = max(len(row[1]) for row in rows)
    head = (t("First way: the main folder"), t("Second way: {name}", name=name))
    lines = [f"{'':<{label}}  {head[0]:<{left}}  {head[1]}"]
    lines += [f"{row[0]:<{label}}  {row[1]:<{left}}  {row[2]}" for row in rows]
    return lines


def _short(text: str) -> str:
    return " ".join(text.split())[:60]


def apply_keep(way: Way, keep: Keep) -> List[str]:
    """Write the kept result into the main folder as one checkpoint, so that Undo takes it back."""
    if keep.conflicts:
        raise WorktreeError(
            t(
                "These files changed in the main folder since that request, so nothing was brought in: {files}",
                files=", ".join(keep.conflicts),
            )
        )
    # The approval may have taken long: what was shown must still be what would be written.
    now = plan_keep(way)
    if now.conflicts or now.writes != keep.writes:
        raise WorktreeError(t("The main folder changed while you looked: run /keep again"))
    restore = CheckpointStore(way.main).begin(t("Kept the second way: {name}", name=way.name))
    try:
        for relative, data, mode in keep.writes:
            restore.write(relative, data, mode)
            if data is not None and _mode(resolve_workspace_path(way.main, relative)) != mode:
                restore.set_mode(relative, mode)  # Only the permission changed, or it changed too.
    except (OSError, RuntimeError) as exc:
        restore.roll_back()
        raise WorktreeError(str(exc)) from exc
    kept = restore.id
    restore.finish()
    # From here on, the copy is compared with what it holds now, and the first way is what came after this.
    way.record.update(
        kept=kept,
        checkpoint=kept + "~",  # Sorts after this keep's own checkpoint, before any later one.
        start={
            relative: _stamp(_file_entry(way.path, relative))
            for relative in sorted(set(_changed(way.path, _base(way))) | set(way.record["start"]))
        },
    )
    _write_record(way.path, way.record)
    return [relative for relative, _data, _mode in keep.writes]


def latest(root: Path, origin: str) -> Optional[Way]:
    """The newest ready copy that was made from the conversation ``origin``."""
    found: List[Tuple[float, Way]] = []
    for name, _branch, path, _changed in worktrees.listing(root):
        record = _read_record(path)
        if (
            record
            and name.startswith(PREFIX)
            and record.get("status") == READY
            and record.get("origin") == origin
        ):
            found.append((record.get("created", 0.0), Way(name, path, root, record)))
    return max(found, key=lambda item: item[0])[1] if found else None


def _status(root: Path) -> List[str]:
    """The paths that differ from the last commit, untracked ones included, as Git lists them."""
    listed = worktrees._git(
        root, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames"
    )
    if listed.returncode:
        raise WorktreeError(listed.stderr.strip() or t("Git failed"))
    return [item[3:] for item in listed.stdout.split("\0") if item]


def _file_entry(root: Path, relative: str) -> Optional[Tuple[bytes, int]]:
    """Content and mode of a plain file; None when it is gone or is a link."""
    path = resolve_workspace_path(root, relative)
    return (path.read_bytes(), _mode(path)) if path.is_file() and not path.is_symlink() else None


def _stamp(entry: Optional[Tuple[bytes, int]]) -> List[Any]:
    """What a record keeps of a file: its digest and mode; [None, 0] when it is absent."""
    return [None, 0] if entry is None else [digest(entry[0]), entry[1]]


def _same(one: List[Any], other: List[Any]) -> bool:
    """Whether two stamps are the same file. Of the mode only the executable bit counts, as in Git:
    the rest follows the umask of whoever wrote the file."""
    return one[0] == other[0] and bool(one[1] & 0o100) == bool(other[1] & 0o100)


def _base(way: Way) -> str:
    """The commit the copy started from; the main folder may have gone on since."""
    base = worktrees._base_of(way.path)
    if not base:
        raise WorktreeError(t("a starting commit that is not known"))
    return base


def _as_committed(way: Way, relative: str, entry: Optional[Tuple[bytes, int]]) -> bool:
    """Whether a file is as the commit has it that the copy started from.

    Its content may be the commit's own or what a checkout makes of it: with Git for Windows the main
    folder often has a file with the line ends of the one, and the copy with those of the other.
    """
    base = _base(way)
    listed = worktrees._git(way.path, "ls-tree", "-z", base, "--", relative)
    if listed.returncode:
        raise WorktreeError(listed.stderr.strip() or t("Git failed"))
    meta = listed.stdout.rstrip("\0").split("\t", 1)[0].split()
    if not meta or meta[1] != "blob" or meta[0] == "120000":
        return entry is None
    if entry is None:
        return False
    if os.name != "nt" and bool(entry[1] & 0o100) != bool(int(meta[0], 8) & 0o100):
        return False
    for form in (("blob", meta[2]), ("--filters", f"{base}:{relative}")):
        found = worktrees._git(way.path, "cat-file", *form, text=False)
        if found.returncode:
            raise WorktreeError(t("Git failed"))
        if found.stdout == entry[0]:
            return True
    return False
