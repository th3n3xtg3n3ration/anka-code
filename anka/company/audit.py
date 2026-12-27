# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The audit log: one line per action, each line holding the hash of the line before it.

A changed line no longer matches its own hash, and the line after it no longer follows it.
Lines cut off at the end are seen through ``head.json``, which records the number and hash of
the last line. The log holds no file contents, and a value that looks like a secret is written
as ``[hidden]``. Nothing in Anka rewrites or removes a line.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from anka.agent.notes import looks_secret
from anka.cli.language import t
from anka.execution.filelock import exclusive
from anka.workspace import atomic_write, config_root

GENESIS = "0" * 64
MAX_TEXT = 300
HIDDEN = "[hidden]"
NAME = re.compile(r"^[a-z][a-z_]{0,29}$")


@dataclass
class Report:
    """What the check found: how many lines were read, and one sentence per problem."""

    lines: int = 0
    problems: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def folder(root: Optional[Path] = None) -> Path:
    return (root or config_root()) / "audit"


def _digest(record: Mapping[str, Any]) -> str:
    text = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clean_fields(fields: Mapping[str, Any]) -> Dict[str, Any]:
    """Keep only short names and plain values. A text that looks like a secret is hidden."""
    clean: Dict[str, Any] = {}
    for key, value in fields.items():
        if not NAME.match(key):
            raise ValueError(f"audit field name is not allowed: {key!r}")
        if value is None or isinstance(value, (bool, int, float)):
            clean[key] = value
            continue
        if not isinstance(value, str):
            # Lists and maps are how file contents get in; only plain values are kept.
            raise TypeError(f"audit field {key!r} must be a text or a number")
        if looks_secret(value):
            clean[key] = HIDDEN
        else:
            clean[key] = value if len(value) <= MAX_TEXT else value[:MAX_TEXT] + "…"
    return clean


def _tail(log: Path) -> tuple:
    """The number and hash of the last readable line, and whether the file ends mid-line."""
    if not log.is_file():
        return 0, GENESIS, False
    size = log.stat().st_size
    with open(log, "rb") as handle:
        handle.seek(max(0, size - 65536))
        blob = handle.read()
    mid_line = not blob.endswith(b"\n")
    for raw in reversed(blob.split(b"\n")):
        if not raw.strip():
            continue
        try:
            record = json.loads(raw.decode("utf-8"))
            return int(record["n"]), str(record["hash"]), mid_line
        except (ValueError, KeyError, TypeError):
            continue
    return 0, GENESIS, mid_line


def append(
    kind: str,
    fields: Optional[Mapping[str, Any]] = None,
    root: Optional[Path] = None,
    now: Callable[[], float] = time.time,
) -> int:
    """Add one line and move the head. Returns the number of the new line."""
    if not NAME.match(kind):
        raise ValueError(f"audit kind is not allowed: {kind!r}")
    directory = folder(root)
    directory.mkdir(parents=True, exist_ok=True)
    log = directory / "log.jsonl"
    # Two consoles or a worker writing at once: each reads the tail again under the lock.
    with exclusive(directory / ".lock"):
        last_n, last_hash, mid_line = _tail(log)
        body: Dict[str, Any] = {
            "n": last_n + 1,
            "time": int(now()),
            "kind": kind,
            "fields": clean_fields(fields or {}),
            "prev": last_hash,
        }
        body["hash"] = _digest(body)
        line = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        with open(log, "ab") as handle:
            # A line cut off earlier stays on its own line, where the check reports it.
            handle.write((b"\n" if mid_line else b"") + line.encode("utf-8") + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        atomic_write(
            directory / "head.json",
            json.dumps({"n": body["n"], "hash": body["hash"]}).encode("utf-8"),
        )
        return int(body["n"])


def check(root: Optional[Path] = None) -> Report:
    """Walk the whole log and say, in plain sentences, what does not add up."""
    directory = folder(root)
    log = directory / "log.jsonl"
    report = Report()
    if not log.is_file():
        return report
    raw_lines = log.read_bytes().split(b"\n")
    if raw_lines and raw_lines[-1] == b"":
        raw_lines.pop()
    prev, expect = GENESIS, 1
    last_good: Optional[Dict[str, Any]] = None
    for number, raw in enumerate(raw_lines, 1):
        try:
            record = json.loads(raw.decode("utf-8"))
            stored = str(record["hash"])
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            report.problems.append(
                t("Line {number} cannot be read: it was cut off or changed.", number=number)
            )
            continue
        body = {key: value for key, value in record.items() if key != "hash"}
        if record.get("prev") != prev:
            report.problems.append(
                t("Line {number} does not follow the line before it.", number=number)
            )
        if _digest(body) != stored:
            report.problems.append(
                t("Line {number} was changed: it does not match its own hash.", number=number)
            )
        if record.get("n") != expect:
            report.problems.append(
                t(
                    "Line {number} has number {n}, expected {expect}.",
                    number=number,
                    n=record.get("n"),
                    expect=expect,
                )
            )
        prev, expect = stored, expect + 1
        report.lines += 1
        last_good = record
    if last_good is None:
        return report
    head_file = directory / "head.json"
    if not head_file.is_file():
        report.problems.append(
            t("The head record is missing, so lines cut off at the end would not show.")
        )
        return report
    try:
        head = json.loads(head_file.read_text(encoding="utf-8"))
        head_n, head_hash = int(head["n"]), str(head["hash"])
    except (ValueError, KeyError, TypeError, OSError):
        report.problems.append(t("The head record cannot be read."))
        return report
    last_n = int(last_good["n"])
    if head_n == last_n and head_hash == prev:
        return report
    if last_n == head_n + 1 and last_good.get("prev") == head_hash:
        return report  # The newest line was written and the process stopped before the head.
    if last_n < head_n:
        report.problems.append(
            t(
                "The log ends at line {last_n}, but the head record says it reaches line {head_n}: lines were cut off at the end.",
                last_n=last_n,
                head_n=head_n,
            )
        )
    else:
        report.problems.append(t("The head record does not match the log."))
    return report


def export(target: Path, root: Optional[Path] = None) -> Report:
    """Copy the log to a new file, after checking it. An existing file is never overwritten."""
    report = check(root)
    log = folder(root) / "log.jsonl"
    data = log.read_bytes() if log.is_file() else b""
    with open(target, "xb") as handle:
        handle.write(data)
    return report


def enabled(settings: Any) -> bool:
    return bool(getattr(settings, "audit", False))
