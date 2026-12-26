# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Keep what a run did, one step per JSON line, and read such a file back.

The file is private (mode 0600), is never written through a symbolic link, and holds no known
secret. Reading it is for people, so the reader treats it as untrusted data.
"""

from __future__ import annotations

import json
import math
import os
import re
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, Optional, Sequence, Union

VERSION = 1
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_LINE_BYTES = 2 * 1024 * 1024
MAX_FIELD_CHARS = 20_000
MAX_DEPTH = 30
# The shortest part of a secret that counts when it is cut off at the end of a text.
MIN_PART_CHARS = 4
HIDDEN = "[secret]"
CUT = "…"
DRAIN_CHUNK = 64 * 1024
# The folder of unattended tasks keeps at most this many files and this many bytes.
KEEP_FILES = 50
KEEP_BYTES = 200 * 1024 * 1024
# The names Anka writes: a task id, which is hex or a safe name, and the extension.
FILE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}\.jsonl")


def check_path(path: Path) -> None:
    """Refuse a file a trajectory must not go to: a link, a missing folder, a non-file, and
    any file with content that is not a trajectory, since writing would empty it."""
    if path.is_symlink():
        raise ValueError(f"{path} is a symbolic link; choose another file")
    if not path.parent.is_dir():
        raise ValueError(f"The folder does not exist: {path.parent}")
    if path.exists() and not path.is_file():
        raise ValueError(f"{path} is not a file")
    if path.exists() and path.stat().st_size and not _is_trajectory(path):
        raise ValueError(f"{path} exists and is not a trajectory; choose another file")


def prune_folder(
    folder: Path,
    reserve: int = MAX_FILE_BYTES,
    keep_files: int = KEEP_FILES,
    keep_bytes: int = KEEP_BYTES,
) -> None:
    """Delete the oldest trajectory files so that one more of ``reserve`` bytes fits.

    Only regular files named the way Anka names them are touched; links never are.
    """
    try:
        entries = []
        for entry in folder.iterdir():
            if not FILE_NAME.fullmatch(entry.name):
                continue
            info = os.lstat(entry)
            if stat.S_ISREG(info.st_mode):
                entries.append((info.st_mtime, entry, info.st_size))
    except OSError:
        return
    entries.sort(key=lambda item: item[0], reverse=True)  # Newest first.
    count, size, full = 0, 0, False
    for _mtime, entry, length in entries:
        fits = count < keep_files - 1 and size + length <= keep_bytes - reserve
        if fits and not full:
            count, size = count + 1, size + length
            continue
        full = True  # Everything older goes too, so the newest are the ones kept.
        try:
            entry.unlink()
        except OSError:
            pass


def _is_trajectory(path: Path) -> bool:
    """Whether the first line is a record that a trajectory writes."""
    with open(path, "rb") as handle:
        first = handle.readline(MAX_LINE_BYTES + 1)
    if len(first) > MAX_LINE_BYTES:
        return False
    try:
        record = json.loads(first.decode("utf-8", errors="strict"))
    except (ValueError, RecursionError):
        return False
    return (
        isinstance(record, dict)
        and record.get("v") == VERSION
        and isinstance(record.get("type"), str)
        and isinstance(record.get("seq"), int)
    )


class Trajectory:
    """Writes the steps of one run. Each line is flushed, so a crash keeps what came before."""

    def __init__(self, fd: Optional[int], secrets: Sequence[str], limit: int) -> None:
        self._fd = fd
        # Longest first, so that a secret is hidden whole and not in parts.
        self._secrets = sorted({secret for secret in secrets if secret}, key=len, reverse=True)
        self._limit = limit
        self._size = 0
        self._seq = 0
        self.closed = fd is None

    @classmethod
    def create(
        cls, path: Path, secrets: Sequence[str] = (), limit: int = MAX_FILE_BYTES
    ) -> "Trajectory":
        """Create or empty the file. O_NOFOLLOW refuses a link even if one appears meanwhile."""
        check_path(path)
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        try:
            fd = os.open(path, flags, 0o600)
        except OSError as exc:
            raise ValueError(f"Cannot write the trajectory to {path}: {exc.strerror}") from exc
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError(f"{path} is not a regular file")
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o600)  # The file may exist already, with other rights.
        except (OSError, ValueError) as exc:
            os.close(fd)
            raise ValueError(str(exc)) from exc
        return cls(fd, secrets, limit)

    def write(self, kind: str, **fields: Any) -> None:
        """Add one step. Secrets are hidden before anything is cut, so a cut cannot show one."""
        if self.closed:
            return
        self._seq += 1
        cleaned = self._clean(fields, 0)
        record = {**cleaned, "v": VERSION, "seq": self._seq, "time": _now(), "type": kind}
        data = _line(record)
        if len(data) > MAX_LINE_BYTES:
            data = _line({"v": VERSION, "seq": self._seq, "type": kind, "dropped": "too large"})
        if self._size + len(data) > self._limit:
            data = _line({"v": VERSION, "seq": self._seq, "type": "limit"})
            self.closed = True
        self._emit(data)

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
        self.closed = True

    def _emit(self, data: bytes) -> None:
        if self._fd is None:
            return
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(self._fd, view) :]
        except OSError:  # A full disk must not stop the task it records.
            self.closed = True
            return
        self._size += len(data)

    def _clean(self, value: Any, depth: int) -> Any:
        if isinstance(value, str):
            return self._text(value)
        if value is None or isinstance(value, (bool, int)):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else None
        if depth >= MAX_DEPTH:
            return CUT
        if isinstance(value, dict):
            return {self._text(str(k)): self._clean(v, depth + 1) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [self._clean(v, depth + 1) for v in value]
        return self._text(str(value))

    def _text(self, text: str) -> str:
        for secret in self._secrets:
            if secret in text:
                text = text.replace(secret, HIDDEN)
        if len(text) <= MAX_FIELD_CHARS:
            return text
        text = text[:MAX_FIELD_CHARS]
        for secret in self._secrets:
            text = _hide_part_at_end(text, secret)
        return text + CUT


def _hide_part_at_end(text: str, secret: str) -> str:
    """Hide the start of a secret that the cut left at the end of the text."""
    for size in range(min(len(secret) - 1, len(text)), MIN_PART_CHARS - 1, -1):
        if text.endswith(secret[:size]):
            return text[:-size] + HIDDEN
    return text


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _line(record: Dict[str, Any]) -> bytes:
    # ASCII only: control characters and any other text come out as escapes.
    return (json.dumps(record, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")


class RecordingEvents:
    """Passes every event on to the interface, and keeps the steps the file needs."""

    def __init__(self, inner: Any, trajectory: Trajectory) -> None:
        self._inner = inner
        self._trajectory = trajectory

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def message(self, text: str) -> None:
        self._trajectory.write("message", text=text)
        self._inner.message(text)

    def notice(self, text: str) -> None:
        self._trajectory.write("notice", text=text)
        self._inner.notice(text)

    def tool_finished(self, name: str, args: Dict[str, Any], outcome: Any) -> None:
        command = getattr(outcome, "command", None)
        self._trajectory.write(
            "tool",
            name=name,
            arguments=args,
            result=outcome.content,
            failed=bool(outcome.failed),
            declined=bool(outcome.declined),
            exit_code=getattr(command, "returncode", None),
        )
        self._inner.tool_finished(name, args, outcome)

    def tests(self, report: Any, attempt: int) -> None:
        self._trajectory.write(
            "tests",
            status=report.status.value,
            reason=report.reason,
            commands=list(report.commands),
            repairs=attempt,
            output=report.output[-MAX_FIELD_CHARS:],
        )
        self._inner.tests(report, attempt)


class RecordingGateway:
    """Passes requests on, and keeps the usage of each one."""

    def __init__(self, inner: Any, trajectory: Trajectory) -> None:
        self._inner = inner
        self._trajectory = trajectory

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def execute_request(self, request: Any) -> Any:
        response = await self._inner.execute_request(request)
        self._trajectory.write(
            "request",
            model=response.model_name,
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
            thinking_tokens=getattr(response, "thinking_tokens", 0),
            cost_usd=response.cost_usd,
            finish_reason=response.finish_reason,
        )
        return response


@dataclass
class Step:
    """A readable line: its number among the readable ones, its line, and its content."""

    number: int
    line: int
    record: Dict[str, Any]


@dataclass
class Damage:
    """A line that could not be read; it is skipped. ``reason`` is one of the DAMAGE codes."""

    line: int
    reason: str


DAMAGE_TOO_LONG, DAMAGE_NOT_JSON, DAMAGE_NOT_STEP = "too_long", "not_json", "not_step"


def read_steps(path: Path) -> Iterator[Union[Step, Damage]]:
    """Yield the steps and the damaged lines in file order, holding one line at a time."""
    with open(path, "rb") as handle:
        line_no = number = 0
        while True:
            raw = handle.readline(MAX_LINE_BYTES + 1)
            if not raw:
                return
            line_no += 1
            if len(raw) > MAX_LINE_BYTES:
                if not raw.endswith(b"\n"):
                    _skip_rest_of_line(handle)
                yield Damage(line_no, DAMAGE_TOO_LONG)
                continue
            text = raw.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except (ValueError, RecursionError):
                yield Damage(line_no, DAMAGE_NOT_JSON)
                continue
            if not isinstance(record, dict) or not isinstance(record.get("type"), str):
                yield Damage(line_no, DAMAGE_NOT_STEP)
                continue
            number += 1
            yield Step(number, line_no, record)


def _skip_rest_of_line(handle: Any) -> None:
    while True:
        chunk = handle.readline(DRAIN_CHUNK)
        if not chunk or chunk.endswith(b"\n"):
            return
