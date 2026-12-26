# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Which request wrote a line of a file, and what proved it.

Each request that changed files leaves one short record in Anka's state folder: the lines it
added, as hashes, with a hash of their neighbours, and the request, model, tests and choices.
A line is matched against the records newest first, so moves and edits elsewhere do not lose
its origin. When no record fits, the answer says so, or names the commit from git blame.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from anka.cli.language import t
from anka.execution.process import GIT
from anka.screen.privacy import clean_text, redact
from anka.workspace import atomic_write, config_root, resolve_workspace_path

logger = logging.getLogger(__name__)

MAX_BYTES = 5_000_000
MAX_REQUEST = 300
# Lines shorter than this, such as "}", are told apart only together with their neighbours.
TRIVIAL = 12


@dataclass
class Answer:
    """What one line is: a recorded request, a commit before Anka, or not sure."""

    line: int
    text: str
    kind: str  # "request", "before" or "unsure"
    how: str = ""  # For "request": "sure", "moved" or "probably"
    record: Optional[Dict[str, Any]] = None
    commit: str = ""
    author: str = ""

    def key(self) -> Tuple[str, str]:
        if self.kind == "request" and self.record is not None:
            return self.kind, str(self.record.get("checkpoint", ""))
        return self.kind, self.commit


def folder() -> Path:
    return config_root() / "why"


def _digest(text: str) -> str:
    return hashlib.blake2b(text.encode("utf-8", "replace"), digest_size=6).hexdigest()


def _file(root: Path, directory: Optional[Path] = None) -> Path:
    key = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:16]
    return (directory or folder()) / f"{key}.jsonl"


def _context(lines: Sequence[str], index: int) -> str:
    before = lines[index - 1].strip() if index > 0 else ""
    after = lines[index + 1].strip() if index + 1 < len(lines) else ""
    return _digest(before + "\n" + after)


def _added(old: Optional[str], new: str) -> List[List[Any]]:
    """The lines of ``new`` that ``old`` does not have, as [number, hash, neighbours]."""
    new_lines = new.split("\n")
    left = Counter(line.strip() for line in old.split("\n")) if old is not None else Counter()
    found: List[List[Any]] = []
    for index, line in enumerate(new_lines):
        key = line.strip()
        if left[key] > 0:
            left[key] -= 1
        else:
            found.append([index + 1, _digest(key), _context(new_lines, index)])
    return found


def _text(data: Optional[bytes]) -> Optional[str]:
    if data is None or b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _append(path: Path, entry: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = memoryview(
        (json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    )
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        while data:
            data = data[os.write(fd, data) :]
    finally:
        os.close(fd)
    if path.stat().st_size > MAX_BYTES:
        _trim(path)


def _trim(path: Path) -> None:
    """Forget the oldest records until the file is well under its size limit."""
    kept: List[bytes] = []
    size = 0
    for line in reversed(path.read_bytes().splitlines(keepends=True)):
        if size + len(line) > MAX_BYTES * 4 // 5:
            break
        kept.append(line)
        size += len(line)
    atomic_write(path, b"".join(reversed(kept)))


def remember(
    root: Path,
    checkpoint: Any,
    *,
    session: str,
    turn: str,
    request: str,
    model: str,
    proof: Dict[str, Any],
    choices: Sequence[Any],
    directory: Optional[Path] = None,
) -> None:
    """Keep what a finished request added to files; never raise, a turn must not fail on it."""
    try:
        files: Dict[str, List[List[Any]]] = {}
        for path in checkpoint.changed:
            if path not in checkpoint.after or path not in checkpoint.before:
                continue  # Large content, which is only on disk.
            before, after = checkpoint.before[path], checkpoint.after[path]
            new = _text(after) if isinstance(after, bytes) else None
            old = _text(before) if before is not None else None
            if new is None or (before is not None and old is None):
                continue
            added = _added(old, new)
            if added:
                files[path] = added
        if not files:
            return
        entry = {
            "checkpoint": checkpoint.id,
            "session": session,
            "turn": turn,
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "request": redact(" ".join(request.split()))[:MAX_REQUEST],
            "model": clean_text(redact(model), 80),
            "proof": proof,
            "choices": [
                [clean_text(redact(c.chosen), 160), clean_text(redact(c.other), 160)]
                for c in list(choices)[:5]
            ],
            "files": files,
        }
        _append(_file(root, directory), entry)
    except Exception:
        logger.debug("why: the record of a request was not kept", exc_info=True)


def forget_session(session_id: str, directory: Optional[Path] = None) -> int:
    """Drop the lines that a conversation wrote into the record; return how many went."""
    removed = 0
    for path in (directory or folder()).glob("*.jsonl"):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        kept, gone = [], 0
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                kept.append(line)  # Not ours to judge: a damaged line stays as it is.
                continue
            if isinstance(entry, dict) and entry.get("session") == session_id:
                gone += 1
            else:
                kept.append(line)
        if gone:
            text = "".join(line + "\n" for line in kept)
            atomic_write(path, text.encode("utf-8"))
            removed += gone
    return removed


def mark_undone(root: Path, checkpoint_id: str, directory: Optional[Path] = None) -> None:
    """Note that the files of a request were taken back, so its lines are not named any more."""
    try:
        _append(_file(root, directory), {"undone": checkpoint_id})
    except Exception:
        logger.debug("why: the undo of a request was not noted", exc_info=True)


def mark_back(root: Path, checkpoint_id: str, directory: Optional[Path] = None) -> None:
    """Note that a request that was undone is in the files again."""
    try:
        _append(_file(root, directory), {"back": checkpoint_id})
    except Exception:
        logger.debug("why: the return of a request was not noted", exc_info=True)


def proof_of(validation: Any) -> Dict[str, Any]:
    """What the tests of a request said, as it is kept."""
    if validation is None:
        return {"tests": "unknown", "reason": "", "commands": []}
    status = getattr(validation.status, "value", str(validation.status))
    return {
        "tests": status,
        "reason": clean_text(redact(str(validation.reason)), 160),
        "commands": [clean_text(redact(c), 160) for c in list(validation.commands)[:3]],
    }


def _load(root: Path, directory: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The records that were not undone, newest first. A broken line is skipped."""
    try:
        raw = _file(root, directory).read_bytes()
    except OSError:
        return []
    records: List[Dict[str, Any]] = []
    undone: Set[str] = set()
    for line in raw.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        if "undone" in item:
            undone.add(str(item["undone"]))
        elif "back" in item:
            undone.discard(str(item["back"]))
        elif isinstance(item.get("files"), dict):
            records.append(item)
    records = [item for item in records if str(item.get("checkpoint", "")) not in undone]
    records.reverse()
    return records


def _index(records: List[Dict[str, Any]]) -> Dict[str, List[Tuple[int, str, str]]]:
    """Hash of a line -> (rank of its record, path, neighbours), newest record first."""
    index: Dict[str, List[Tuple[int, str, str]]] = {}
    for rank, record in enumerate(records):
        for path, entries in record["files"].items():
            for entry in entries:
                try:
                    _, line_hash, neighbours = entry
                except (TypeError, ValueError):
                    continue
                index.setdefault(str(line_hash), []).append((rank, path, str(neighbours)))
    return index


def _blame(root: Path, relative: str, start: int, end: int) -> Dict[int, Tuple[str, str]]:
    """Line -> (commit, author) from git blame; empty when git cannot tell."""
    try:
        done = subprocess.run(
            [
                *GIT,
                "-C",
                str(root),
                "blame",
                "--no-textconv",
                "--porcelain",
                "-L",
                f"{start},{end}",
                "--",
                relative,
            ],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if done.returncode != 0:
        return {}
    authors: Dict[str, str] = {}
    found: Dict[int, Tuple[str, str]] = {}
    sha, number = "", 0
    for raw in done.stdout.decode("utf-8", "replace").splitlines():
        head = re.match(r"^([0-9a-f]{40}) \d+ (\d+)", raw)
        if head:
            sha, number = head.group(1), int(head.group(2))
        elif raw.startswith("author "):
            authors[sha] = clean_text(raw[7:], 80)
        elif raw.startswith("\t"):
            found[number] = (sha, authors.get(sha, ""))
    return found


def parse_target(target: str) -> Tuple[str, int, int]:
    """Read ``app.py:12`` or ``app.py:10-20`` into the path and the first and last line."""
    path, sep, span = target.strip().rpartition(":")
    match = re.fullmatch(r"(\d+)(?:-(\d+))?", span.strip())
    if not sep or not path or match is None:
        raise ValueError(t("Write the file and the line, such as app.py:12 or app.py:10-20"))
    start = int(match.group(1))
    end = int(match.group(2) or start)
    if start < 1 or end < start:
        raise ValueError(t("The lines count from 1 up, and the end is not before the start"))
    return path.strip().replace("\\", "/").removeprefix("./"), start, end


def explain(root: Path, target: str, *, directory: Optional[Path] = None) -> List[Answer]:
    """Say, for each line of the target, which request wrote it."""
    relative, start, end = parse_target(target)
    path = resolve_workspace_path(root, relative)
    if not path.is_file():
        raise ValueError(t("{path} is not a file in this project", path=relative))
    lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if end > len(lines):
        raise ValueError(t("{path} has only {count} lines", path=relative, count=len(lines)))
    records = _load(root, directory)
    index = _index(records)
    answers: List[Answer] = []
    unmatched: List[int] = []
    for number in range(start, end + 1):
        text = lines[number - 1]
        key = text.strip()
        neighbours = _context(lines, number - 1)
        found = index.get(_digest(key), [])
        same = [item for item in found if item[2] == neighbours]
        near = [item for item in same if item[1] == relative]
        answer = Answer(number, text, "unsure")
        pool = near or same
        # A short line that several requests wrote alike cannot be told apart: not sure.
        alike = len(key) < TRIVIAL and len({item[0] for item in found}) > 1
        if pool and not alike:
            rank, how = min(pool)[0], "sure" if near else "moved"
            answer = Answer(number, text, "request", how, records[rank])
        elif found and len(found) == 1 and len(key) >= TRIVIAL:
            answer = Answer(number, text, "request", "probably", records[found[0][0]])
        elif not found:
            unmatched.append(number)
        answers.append(answer)
    if unmatched:
        blame = _blame(root, relative, start, end)
        for answer in answers:
            if answer.line in unmatched:
                sha, author = blame.get(answer.line, ("", ""))
                if sha and not sha.startswith("0" * 8):
                    answer.kind, answer.commit, answer.author = "before", sha[:8], author
    return answers


def lines_for(root: Path, target: str, *, directory: Optional[Path] = None) -> List[str]:
    """The answer as text lines, grouped where consecutive lines share their origin."""
    answers = explain(root, target, directory=directory)
    relative = parse_target(target)[0]
    out: List[str] = []
    groups: List[List[Answer]] = []
    for answer in answers:
        if groups and groups[-1][-1].key() == answer.key() and groups[-1][-1].how == answer.how:
            groups[-1].append(answer)
        else:
            groups.append([answer])
    for group in groups:
        first, last = group[0].line, group[-1].line
        span = str(first) if first == last else f"{first}-{last}"
        head = group[0]
        out.append(f"{relative}:{span}")
        if head.kind == "request" and head.record is not None:
            record = head.record
            out.append(
                t("  request: {request}", request=clean_text(str(record.get("request", "")), 400))
            )
            out.append(
                t(
                    "  when: {when}, model {model}",
                    when=clean_text(str(record.get("time", "")), 16).replace("T", " "),
                    model=clean_text(str(record.get("model", "")), 80),
                )
            )
            out.append(t("  tests: {result}", result=_tests(record.get("proof", {}))))
            for chosen, other in record.get("choices", []):
                out.append(
                    t("  choice: {chosen} (other option: {other})", chosen=chosen, other=other)
                )
            if head.how == "probably":
                out.append(
                    t("  probably: this text was written once, and its neighbours changed since")
                )
            if head.how == "moved":
                out.append(
                    t("  moved: the same line with the same lines around it is in another file")
                )
        elif head.kind == "before":
            out.append(
                t(
                    "  before Anka's records: commit {commit} by {author}",
                    commit=head.commit,
                    author=head.author,
                )
            )
        else:
            out.append(t("  not sure"))
    return out


def _tests(proof: Dict[str, Any]) -> str:
    status = str(proof.get("tests", "not_run"))
    commands = ", ".join(str(c) for c in proof.get("commands", []))
    if status == "passed":
        return t("passed ({commands})", commands=commands) if commands else t("passed")
    if status == "failed":
        return t("failed ({commands})", commands=commands) if commands else t("failed")
    if status == "unknown":  # The model may have run some itself; only Anka's own check counts.
        return t("Anka checked none after it")
    reason = clean_text(str(proof.get("reason", "")), 160)
    return t("not run: {reason}", reason=reason) if reason else t("not run")
