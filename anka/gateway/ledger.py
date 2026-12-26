# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What finished model requests used, kept in one file per month on this computer."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from anka.workspace import config_root

logger = logging.getLogger("anka.gateway.ledger")

# Room for more than 100,000 requests a month. A full file takes no more of them.
MAX_FILE_BYTES = 20_000_000
# The longest overview, a leap year, touches 13 months, or 14 across time zones.
MAX_DAYS = 366
KEEP_MONTHS = 14
MAX_MODEL_CHARS = 200
MONTH_FILE = re.compile(r"\d{4}-\d{2}\.jsonl")
LOCK_OFFSET = 1 << 30  # Far behind the content, so that the lock never blocks readers.


@dataclass
class UsageEntry:
    """One finished request."""

    time: float
    project: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    # None: the provider did not say what is needed to know it.
    cost_usd: Optional[float]


@dataclass
class Spending:
    """The sum of some requests."""

    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    known_usd: float = 0.0
    # Requests whose cost is not known, so that the sum is only a lower limit.
    unpriced: int = 0

    @property
    def tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def cost_usd(self) -> Optional[float]:
        """Return the known cost, or None when a zero would only mean "unknown"."""
        return None if self.unpriced and not self.known_usd else self.known_usd

    def add(self, entry: UsageEntry) -> None:
        self.requests += 1
        self.prompt_tokens += entry.prompt_tokens
        self.completion_tokens += entry.completion_tokens
        if entry.cost_usd is None:
            self.unpriced += 1
        else:
            self.known_usd += entry.cost_usd

    def to_dict(self) -> Dict[str, Any]:
        cost = self.cost_usd
        return {
            "requests": self.requests,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cost_usd": None if cost is None else round(cost, 6),
            "requests_without_cost": self.unpriced,
        }


@dataclass
class Overview:
    """Spending over some days, up to today."""

    first: date
    last: date
    total: Spending = field(default_factory=Spending)
    project: Spending = field(default_factory=Spending)
    # Only days with requests, the oldest first.
    days: Dict[date, Spending] = field(default_factory=dict)
    # The most expensive first.
    models: Dict[str, Spending] = field(default_factory=dict)
    # Whether a month had more requests than its file takes.
    incomplete: bool = False


def record(entry: UsageEntry) -> None:
    """Note a finished request. A full disk or a read-only folder must not stop the work."""
    try:
        _append(entry)
    except Exception as exc:
        logger.debug("Usage was not recorded: %s", exc)


def overview(days: int, project: Optional[Path] = None) -> Overview:
    """Add up the last days, counting today as one of them."""
    today = date.today()
    result = Overview(first=today - timedelta(days=days - 1), last=today)
    here = str(project) if project is not None else None
    by_day: Dict[date, Spending] = {}
    by_model: Dict[str, Spending] = {}
    start, end = _midnight(result.first), _midnight(today + timedelta(days=1))
    for path in _files_since(start):
        result.incomplete = result.incomplete or _is_full(path)
        for entry in _read(path):
            if not start <= entry.time < end:
                continue
            result.total.add(entry)
            by_day.setdefault(date.fromtimestamp(entry.time), Spending()).add(entry)
            by_model.setdefault(entry.model, Spending()).add(entry)
            if entry.project == here:
                result.project.add(entry)
    result.days = dict(sorted(by_day.items()))
    result.models = dict(
        sorted(by_model.items(), key=lambda item: (-item[1].known_usd, -item[1].tokens, item[0]))
    )
    return result


def _midnight(day: date) -> float:
    return datetime(day.year, day.month, day.day).timestamp()


def _month(moment: float) -> str:
    # UTC, so that a journey does not move a request to another file.
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m")


def _folder() -> Path:
    return config_root() / "usage"


def _files_since(start: float) -> List[Path]:
    first = f"{_month(start)}.jsonl"
    try:
        found = [path for path in _folder().iterdir() if MONTH_FILE.fullmatch(path.name)]
    except OSError:
        return []
    return sorted(path for path in found if path.name >= first)


def _is_full(path: Path) -> bool:
    try:
        return path.stat().st_size >= MAX_FILE_BYTES
    except OSError:
        return False


def _append(entry: UsageEntry) -> None:
    folder = _folder()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    line = json.dumps(
        {
            "time": round(entry.time, 3),
            "project": entry.project,
            "model": entry.model[:MAX_MODEL_CHARS],
            "input": entry.prompt_tokens,
            "output": entry.completion_tokens,
            "cost_usd": entry.cost_usd,
        }
    )
    # The line break comes first: a line cut off by a crash then spoils only itself.
    data = f"\n{line}".encode()
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)
    handle = os.open(folder / f"{_month(entry.time)}.jsonl", flags, 0o600)
    try:
        size = os.fstat(handle).st_size
        if size >= MAX_FILE_BYTES:
            return
        # One write to a file opened for appending: other processes cannot get in between.
        with _alone(handle):
            os.write(handle, data)
    finally:
        os.close(handle)
    if not size:
        _forget_old_months(entry.time)


@contextmanager
def _alone(handle: int) -> Iterator[None]:
    """Keep other processes out on Windows, where appending is a seek and then a write."""
    if sys.platform != "win32":
        yield
        return
    import msvcrt

    locked = False
    for _ in range(100):
        os.lseek(handle, LOCK_OFFSET, os.SEEK_SET)
        try:
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
            locked = True
            break
        except OSError:
            time.sleep(0.005)
    try:
        yield
    finally:
        if locked:
            os.lseek(handle, LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(handle, msvcrt.LK_UNLCK, 1)


def _forget_old_months(now: float) -> None:
    """Delete what no overview reaches any more, once a month."""
    today = datetime.fromtimestamp(now, timezone.utc)
    months = today.year * 12 + today.month - 1 - KEEP_MONTHS
    oldest = f"{months // 12:04d}-{months % 12 + 1:02d}.jsonl"
    for path in _folder().iterdir():
        if MONTH_FILE.fullmatch(path.name) and path.name < oldest:
            path.unlink()


def _read(path: Path) -> Iterator[UsageEntry]:
    try:
        with open(path, "rb") as handle:
            for line in handle:
                entry = _parse(line)
                if entry is not None:
                    yield entry
    except OSError as exc:
        logger.debug("Usage cannot be read: %s", exc)


def _parse(line: bytes) -> Optional[UsageEntry]:
    """Return the request of a line, or None for a damaged one."""
    try:
        data = json.loads(line)
        cost = data["cost_usd"]
        entry = UsageEntry(
            time=float(data["time"]),
            project=str(data["project"]),
            model=str(data["model"]),
            prompt_tokens=int(data["input"]),
            completion_tokens=int(data["output"]),
            cost_usd=None if cost is None else float(cost),
        )
        numbers = (entry.time, entry.prompt_tokens, entry.completion_tokens, entry.cost_usd or 0.0)
        return entry if all(math.isfinite(n) and n >= 0 for n in numbers) else None
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return None
