# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Copies brought together: their changes tried on one result, then put in the main folder.

Nothing is committed, pushed or deleted by itself. The trial runs in a scratch worktree under
the data folder; bringing in writes the files through the checkpoint store, so Undo takes
them back. A copy's changes are read from a snapshot commit made beside it, so its own files,
index and running work are never touched.
"""

from __future__ import annotations

import difflib
import os
import secrets
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from anka.agent.symbols import symbols_of
from anka.cli import worktree as worktrees
from anka.cli.language import t
from anka.cli.worktree import WorktreeError
from anka.execution.checkpoint import CheckpointStore
from anka.execution.validation import ValidationReport, ValidationStatus, WorkspaceValidator
from anka.workspace import remove_tree

MAX_LEAVE_OUT = 5  # Trials that name the copy which brings a failure, at most.
TEST_SECONDS = 300.0
IDENTITY = {
    "GIT_AUTHOR_NAME": "Anka",
    "GIT_AUTHOR_EMAIL": "anka@localhost",
    "GIT_COMMITTER_NAME": "Anka",
    "GIT_COMMITTER_EMAIL": "anka@localhost",
}
NO_SIGNING = ("-c", "commit.gpgsign=false")
STATUS = ("status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")
ZERO = "0" * 40


@dataclass(frozen=True)
class Copy:
    name: str
    path: Path
    branch: str
    base: str  # The commit the copy started from.
    commit: str  # A snapshot of its files as they are now, on top of its own HEAD.
    files: Tuple[str, ...]  # Paths that differ from the base.


@dataclass
class Verdict:
    """What happens when one copy goes in, alone or after the copies before it."""

    name: str
    clean: bool
    conflicts: Tuple[str, ...] = ()
    reason: str = ""  # Plain words for a merge that failed without conflicts.


@dataclass
class Together:
    root: Path
    copies: List[Copy] = field(default_factory=list)
    head: str = ""  # The main folder's commit the trial starts from.
    overlaps: List[str] = field(default_factory=list)
    alone: Dict[str, Verdict] = field(default_factory=dict)
    combined: Dict[str, Verdict] = field(default_factory=dict)
    included: List[str] = field(default_factory=list)  # In order; they go in together.
    result: str = ""  # The commit of the trial; empty when nothing merged.
    tests: Optional[ValidationReport] = None
    culprits: List[str] = field(default_factory=list)  # Leaving one out makes the tests pass.
    unchecked: int = 0  # Copies beyond the first few, not tried without.
    brought: List[str] = field(default_factory=list)  # Paths put in the main folder.


def _lines(folder: Path, *args: str) -> List[str]:
    result = worktrees._git(folder, *args)
    if result.returncode:
        raise WorktreeError(result.stderr.strip() or t("Git failed"))
    return [item for item in result.stdout.split("\0") if item]


def _snapshot(path: Path, head: str, name: str) -> str:
    """A commit with the copy's files as they are now, made without touching the copy.

    Git adds every file from the working folder to a temporary index that starts from HEAD, so
    line endings are converted as Git does when saving. The copy's own index is not used: its
    stored file information went stale once Git had looked at the copy, and then a change went
    unseen.
    """
    with tempfile.TemporaryDirectory(prefix="anka-snapshot-") as directory:
        env = {**IDENTITY, "GIT_INDEX_FILE": str(Path(directory) / "index")}
        worktrees._done(path, "read-tree", head, extra=env)
        worktrees._done(path, "add", "-A", extra=env)
        # Files the copy tracks although a rule ignores them: they are its work too.
        forced = [
            item for item in _lines(path, "ls-files", "-z", "--cached") if (path / item).is_file()
        ]
        for start in range(0, len(forced), 200):
            worktrees._done(path, "add", "-f", "--", *forced[start : start + 200], extra=env)
        tree = worktrees._done(path, "write-tree", extra=env)
        return worktrees._done(
            path, "commit-tree", tree, "-p", "HEAD", "-m", f"Anka copy {name}", extra=env
        )


def _mode_of(path: Path) -> str:
    executable = os.name != "nt" and bool(path.stat().st_mode & 0o111)
    return "100755" if executable else "100644"


def _copies(root: Path, names: Sequence[str]) -> List[Copy]:
    found = {name: (branch, path) for name, branch, path, _changed in worktrees.listing(root)}
    for name in names:
        if name not in found:
            raise WorktreeError(t("No worktree named {name} was made by Anka here", name=name))
    chosen = list(names) if names else sorted(found)
    copies = []
    for name in chosen:
        branch, path = found[name]
        head = worktrees._done(path, "rev-parse", "HEAD")
        base = worktrees._base_of(path) or head
        commit = _snapshot(path, head, name)
        files = _lines(root, "diff-tree", "-r", "-z", "--name-only", "--no-renames", base, commit)
        if files or names:  # Asked for by name, a copy without changes is still shown.
            copies.append(Copy(name, path, branch, base, commit, tuple(files)))
    return copies


def _refuse_filters(root: Path) -> None:
    """Git runs a repository's own filters and merge drivers; none may run here, so refuse."""
    names = set()
    folders = [root, *(entry.path for entry in worktrees._entries(root) if entry.path.is_dir())]
    for folder in folders:  # A copy can have settings of its own.
        result = worktrees._git(
            folder,
            # With --includes, since .git/config may name another file; the user's own may run.
            *("config", "--show-scope", "--includes", "--name-only", "--get-regexp"),
            r"^(filter|merge)\..*\.",
        )
        if result.returncode not in (0, 1):
            raise WorktreeError(result.stderr.strip() or t("Git failed"))
        scopes = [line.partition("\t")[::2] for line in result.stdout.splitlines()]
        names |= {name for scope, name in scopes if scope not in ("global", "system")}
    if names:
        raise WorktreeError(
            t(
                "This repository defines filters or merge drivers ({names}), which Anka does not "
                "run, so copies cannot be brought together here",
                names=", ".join(sorted(names)),
            )
        )


def _text_at(root: Path, revision: str, relative: str) -> str:
    result = worktrees._git(root, "cat-file", "blob", f"{revision}:{relative}", text=False)
    return result.stdout.decode("utf-8", "replace") if result.returncode == 0 else ""


def _changed_lines(old: str, new: str) -> Set[int]:
    """Line numbers (from 1) of the old text that an edit replaced or removed, or inserted at."""
    before, after = old.splitlines(), new.splitlines()
    matcher = difflib.SequenceMatcher(None, before, after)
    marked: Set[int] = set()
    for tag, first, last, _start, _end in matcher.get_opcodes():
        if tag != "equal":
            marked.update(range(first + 1, max(last, first + 1) + 1))
    return marked


def _functions_at(old: str, relative: str, lines: Set[int]) -> Set[str]:
    """The innermost definitions of the old text that the changed lines belong to."""
    found: Set[str] = set()
    symbols = symbols_of(relative, old)
    for line in lines:
        inside = [item for item in symbols if item.line <= line <= item.end]
        if inside:
            found.add(max(inside, key=lambda item: item.depth).name)
    return found


def _overlaps(root: Path, copies: Sequence[Copy]) -> List[str]:
    """In words: which copies change the same file, the same lines or the same function."""
    by_file: Dict[str, List[Tuple[str, Set[int], Set[str]]]] = {}
    for copy in copies:
        for relative in copy.files:
            old = _text_at(root, copy.base, relative)
            new = _text_at(root, copy.commit, relative)
            lines = _changed_lines(old, new)
            names = _functions_at(old, relative, lines)
            by_file.setdefault(relative, []).append((copy.name, lines, names))
    sentences = []
    for relative, changes in sorted(by_file.items()):
        for index, (first, lines, names) in enumerate(changes):
            for second, other_lines, other_names in changes[index + 1 :]:
                same_names = sorted(names & other_names)
                if same_names:
                    sentences.append(
                        t(
                            "{first} and {second} both change {names} in {file}",
                            first=first,
                            second=second,
                            names=", ".join(same_names),
                            file=relative,
                        )
                    )
                elif lines & other_lines:
                    sentences.append(
                        t(
                            "{first} and {second} both change the same lines of {file}",
                            first=first,
                            second=second,
                            file=relative,
                        )
                    )
                else:
                    sentences.append(
                        t(
                            "{first} and {second} both change {file}",
                            first=first,
                            second=second,
                            file=relative,
                        )
                    )
    return sentences


def _reset(scratch: Path, head: str) -> None:
    worktrees._done(scratch, "reset", "-q", "--hard", head)
    worktrees._done(scratch, "clean", "-q", "-f", "-d", "-x")


def _merge(scratch: Path, copy: Copy) -> Verdict:
    """Merge one copy's snapshot into the scratch folder; a failed merge is undone."""
    result = worktrees._git(
        scratch,
        *NO_SIGNING,
        "merge",
        "--no-edit",
        "-m",
        f"Anka copy {copy.name}",
        copy.commit,
        extra=IDENTITY,
    )
    if result.returncode == 0:
        return Verdict(copy.name, True)
    conflicts = tuple(_lines(scratch, "diff", "--name-only", "--diff-filter=U", "-z"))
    worktrees._git(scratch, "merge", "--abort")
    reason = "" if conflicts else (result.stderr.strip() or t("Git failed"))
    return Verdict(copy.name, False, conflicts, reason)


def unsaved(cwd: Path) -> bool:
    """Whether the main folder has changes that a new copy would not have."""
    return bool(_lines(worktrees._repository(cwd), *STATUS))


def snapshot(path: Path, name: str) -> str:
    """The commit of a copy's files as they are now; the copy itself stays as it is."""
    return _snapshot(path, worktrees._done(path, "rev-parse", "HEAD"), name)


def join(folder: Path, commit: str, name: str) -> Verdict:
    """Merge a snapshot of one copy into another copy; a failed merge is undone.

    The same commit must serve every copy that starts from it: Git then knows their common part,
    and the copies do not conflict over it later.
    """
    return _merge(folder, Copy(name, folder, "", "", commit, ()))


def _test(scratch: Path, timeout: float) -> ValidationReport:
    return WorkspaceValidator(scratch, timeout_seconds=timeout).validate([], whole=True)


def check(
    cwd: Path, names: Sequence[str] = (), run_tests: bool = True, timeout: float = TEST_SECONDS
) -> Together:
    """Try the copies together in a scratch folder: each alone, then in order, then the tests."""
    root = worktrees._repository(cwd)
    _refuse_filters(root)
    copies = _copies(root, names)
    result = Together(root=root, copies=copies)
    if not copies:
        return result
    result.head = worktrees._head(root)
    result.overlaps = _overlaps(root, copies)
    home = worktrees._home(root)
    home.mkdir(parents=True, exist_ok=True)
    scratch = home / f"trial-{secrets.token_hex(4)}"
    worktrees._done(root, "worktree", "add", "--detach", "-q", str(scratch), result.head)
    try:
        for copy in copies:
            _reset(scratch, result.head)
            result.alone[copy.name] = _merge(scratch, copy)
        _reset(scratch, result.head)
        for copy in copies:
            if not result.alone[copy.name].clean:
                continue
            verdict = _merge(scratch, copy)
            if verdict.clean:
                result.included.append(copy.name)
            else:
                result.combined[copy.name] = verdict
        if result.included:
            result.result = worktrees._done(scratch, "rev-parse", "HEAD")
        if run_tests and result.included:
            result.tests = _test(scratch, timeout)
            if result.tests.status == ValidationStatus.FAILED:
                _find_culprits(root, scratch, result, timeout)
    finally:
        _discard(root, scratch)
    return result


def _find_culprits(root: Path, scratch: Path, result: Together, timeout: float) -> None:
    """Leave one copy out at a time; the copies whose absence makes the tests pass bring it."""
    chosen = {copy.name: copy for copy in result.copies}
    result.unchecked = max(0, len(result.included) - MAX_LEAVE_OUT)
    for name in result.included[:MAX_LEAVE_OUT]:
        _reset(scratch, result.head)
        rest = [chosen[other] for other in result.included if other != name]
        if any(not _merge(scratch, copy).clean for copy in rest):
            continue  # Without this one the others would conflict; nothing to say.
        if _test(scratch, timeout).status == ValidationStatus.PASSED:
            result.culprits.append(name)


def _discard(root: Path, scratch: Path) -> None:
    worktrees._git(root, "worktree", "remove", "--force", str(scratch))
    remove_tree(scratch)
    worktrees._git(root, "worktree", "prune")


def _raw_changes(root: Path, head: str, result: str) -> List[Tuple[str, Optional[bytes], int]]:
    """Each path that differs between two commits, with its content as a checkout writes it."""
    raw = worktrees._git(root, "diff-tree", "-r", "-z", "--no-renames", head, result, text=False)
    if raw.returncode:
        raise WorktreeError(t("Git failed"))
    tokens = [item for item in raw.stdout.split(b"\0") if item]
    changes = []
    for meta, path in zip(tokens[::2], tokens[1::2]):
        fields = meta.decode("ascii").lstrip(":").split()
        new_mode, new_sha = fields[1], fields[3]
        relative = os.fsdecode(path)
        if new_sha == ZERO:
            changes.append((relative, None, 0o644))
            continue
        if new_mode == "120000":
            raise WorktreeError(t("Symbolic links are not brought in: {file}", file=relative))
        blob = worktrees._git(
            root, "cat-file", "--filters", f"--path={relative}", new_sha, text=False
        )
        if blob.returncode:
            raise WorktreeError(t("Git failed"))
        changes.append((relative, blob.stdout, 0o755 if new_mode == "100755" else 0o644))
    return changes


def _clashes(root: Path, head: str, paths: Sequence[str]) -> List[str]:
    """Paths that exist in the main folder and are not tracked in HEAD, or have changed there."""
    tracked = set(_lines(root, "ls-tree", "-r", "-z", "--name-only", head))
    changed = {item[3:] for item in _lines(root, *STATUS)}
    found = []
    for relative in paths:
        present = (root / relative).exists() or (root / relative).is_symlink()
        if present and (relative not in tracked or relative in changed):
            found.append(relative)
    return found


def bring_in(cwd: Path, names: Sequence[str]) -> Together:
    """Put the copies that go in together into the main folder as uncommitted changes."""
    return apply(check(cwd, names))


def still_current(result: Together) -> bool:
    """Whether the copies are as they were when they were tried."""
    wanted = {copy.name: copy for copy in result.copies if copy.name in result.included}
    try:
        now = {copy.name: copy for copy in _copies(result.root, sorted(wanted))}
        return all(
            worktrees._done(result.root, "rev-parse", f"{now[name].commit}^{{tree}}")
            == worktrees._done(result.root, "rev-parse", f"{copy.commit}^{{tree}}")
            for name, copy in wanted.items()
        )
    except WorktreeError:  # Such as a copy that was removed.
        return False


def apply(result: Together) -> Together:
    """Bring in what a check found, if its tests allow it and the main folder is unchanged."""
    if not result.included:
        raise WorktreeError(t("None of these copies goes in cleanly: nothing was brought in"))
    if result.tests is not None and result.tests.status == ValidationStatus.FAILED:
        if result.culprits:
            raise WorktreeError(
                t(
                    "{names} do not work together, so nothing was brought in. Leave one of "
                    "them out, or fix the tests first.",
                    names=", ".join(result.culprits),
                )
            )
        raise WorktreeError(
            t("Together these tests fail, so nothing was brought in. Fix the tests first.")
        )
    # Tests take minutes: the main folder must still be where the trial started.
    if worktrees._head(result.root) != result.head:
        raise WorktreeError(
            t("The main folder changed while the copies were tried: run together again")
        )
    changes = _raw_changes(result.root, result.head, result.result)
    clash = _clashes(result.root, result.head, [relative for relative, _data, _mode in changes])
    if clash:
        raise WorktreeError(
            t(
                "The main folder has uncommitted or untracked files in {files}; save or undo them first",
                files=", ".join(clash),
            )
        )
    store = CheckpointStore(result.root)
    restore = store.begin(f"Brought together: {', '.join(result.included)}")
    try:
        for relative, data, mode in changes:
            restore.write(relative, data, mode)
    except (OSError, RuntimeError) as exc:
        restore.roll_back()
        raise WorktreeError(str(exc)) from exc
    restore.finish()
    result.brought = [relative for relative, _data, _mode in changes]
    return result


def remove_brought(cwd: Path, names: Sequence[str], confirm: Callable[[str], bool]) -> List[str]:
    """Remove copies whose files are all in the main folder already; nothing unsaved is lost."""
    root = worktrees._repository(cwd)
    _refuse_filters(root)
    removed = []
    for name in names:
        entry = worktrees._owned(root, name)
        tip = worktrees._done(entry.path, "rev-parse", "HEAD")
        if tip != worktrees._base_of(entry.path):
            raise WorktreeError(
                t("{name} has commits that are not merged into the main folder", name=name)
            )
        for line in _lines(entry.path, *STATUS, "--ignored=matching"):
            relative = line[3:]
            if line.startswith("!! ") and Path(relative).name in worktrees.CACHES:
                continue
            if line.startswith("!! "):
                raise WorktreeError(t("{name} has ignored files; keep it", name=name))
            if not _same_as_main(entry.path, root / relative, relative):
                raise WorktreeError(
                    t("{file} in {name} is not in the main folder yet", file=relative, name=name)
                )
        if not confirm(name):
            continue
        worktrees._done(root, "worktree", "remove", "--force", str(entry.path))
        worktrees._done(root, "update-ref", "-d", f"refs/heads/{entry.branch}", tip)
        worktrees._base_file(entry.path).unlink(missing_ok=True)
        removed.append(name)
    return removed


def _same_as_main(copy_path: Path, main_path: Path, relative: str) -> bool:
    mine = copy_path / relative
    if not mine.is_file():
        return not main_path.is_file()
    if not main_path.is_file():
        return False
    if mine.read_bytes() == main_path.read_bytes():
        return True

    def as_git_saves_it(path: Path) -> str:
        # On Windows the two may differ in line endings only.
        return worktrees._done(copy_path, "hash-object", f"--path={relative}", "--", str(path))

    return as_git_saves_it(mine) == as_git_saves_it(main_path)


def describe(result: Together) -> List[str]:
    """What happened, in plain words, one line per copy and per fact."""
    if not result.copies:
        return [t("No copy of this project has changes")]
    lines = []
    for copy in result.copies:
        files = ", ".join(copy.files) or t("no changes")
        if copy.name in result.included:
            state = t("goes in cleanly")
            if result.tests is not None and result.tests.status == ValidationStatus.FAILED:
                state = t("goes in, but together these tests fail")
        elif copy.name in result.alone and not result.alone[copy.name].clean:
            state = _conflict_words(result.alone[copy.name])
        else:
            state = _conflict_words(result.combined.get(copy.name))
        lines.append(f"{copy.name}: {files}. {state}")
    lines.extend(result.overlaps)
    if result.tests is None:
        if result.included:
            lines.append(t("The tests were not run"))
    elif result.tests.status == ValidationStatus.PASSED:
        lines.append(t("The tests pass with all of them together"))
    elif result.tests.status == ValidationStatus.NOT_RUN:
        lines.append(t("The tests did not run: {reason}", reason=result.tests.reason))
    else:
        lines.append(t("Together these tests fail"))
        if len(result.culprits) == 1:
            lines.append(t("Leaving {name} out makes them pass", name=result.culprits[0]))
        elif result.culprits:
            lines.append(t("{names} do not work together", names=", ".join(result.culprits)))
        elif result.included:
            lines.append(t("They fail without the copies too, so the failure was there before"))
        if result.unchecked:
            lines.append(t("{count} more copies were not tried without", count=result.unchecked))
    if result.brought:
        lines.append(
            t(
                "Brought in {count} files as uncommitted changes; anka undo takes them back",
                count=len(result.brought),
            )
        )
    return lines


def _conflict_words(verdict: Optional[Verdict]) -> str:
    if verdict is None or verdict.clean:
        return t("goes in cleanly")
    if verdict.conflicts:
        return t("conflicts in {files}", files=", ".join(verdict.conflicts))
    return t("cannot be merged: {reason}", reason=verdict.reason)
