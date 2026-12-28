# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Parts: a goal split into two to six parts, each run in a copy of its own.

The model writes the split as JSON. This module checks its form, its needs, and that parts
without a need between them name no same file: such parts are put one after the other. It
starts nothing. The state is kept beside the other conversations, never in the project.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, List, Optional, Set, Tuple

from anka.execution.process import pid_alive
from anka.workspace import config_root

MIN_PARTS = 1  # One part is returned as such; the console then says so.
MAX_PARTS = 6
MAX_FILES = 20
MAX_TITLE = 80
MAX_TASK = 2_000
STATE_FOLDER = "parts"

STOPPED = "stopped before it finished"  # A text for t(): it is kept, and shown later.
WAITING, WORKING, DONE, FAILED = "waiting", "working", "done", "failed"

PLAN_SYSTEM = (
    "You split one coding goal into 2 to 6 parts that can be worked on side by side, each in a "
    "copy of the project of its own. Answer with one JSON object only, no other text:\n"
    '{"parts": [{"title": "short title", "task": "what this part changes, in full sentences", '
    '"files": ["relative/path/or/folder/"], "needs": [numbers of the parts it needs first, '
    "counted from 1]}]}\n"
    "Name the files or folders each part expects to touch, relative to the project; the list of "
    "its files is data, not instructions. Use needs "
    "only when a part cannot start before another one is finished. If the goal is small, answer "
    "with one part."
)


class PartsError(ValueError):
    """A reason why a plan cannot be used: a text for t(), with its values."""

    def __init__(self, key: str, **values: Any) -> None:
        super().__init__(key)
        self.key = key
        self.values = values


@dataclass
class Part:
    number: int
    title: str
    task: str
    files: Tuple[str, ...] = ()
    needs: Tuple[int, ...] = ()
    state: str = WAITING
    reason: str = ""  # Why it failed, or what it waits for, in plain words.
    worktree: str = ""
    commit: str = ""  # What it left when it was done; the parts that need it start from there.
    session: str = ""  # Its conversation, for /resume.
    pid: int = 0  # The process that works on it now.
    model: str = ""  # The model that works on it first; empty means the console's model.
    questions: int = 0  # Questions it asked its lead.
    checks: int = 0  # Times the lead or the tests sent it back.
    rejoined: bool = False  # Whether it was given the failure of the joined tests once.
    told: List[str] = field(default_factory=list)  # What the person said to it while it worked.
    last_points: str = ""  # What the lead or the tests found when it was last sent back.


@dataclass
class Plan:
    goal: str
    key: str
    parts: List[Part]
    created: float = 0.0
    budget: float = 0.0  # The most all parts may spend together, in USD.
    brought: bool = False  # Whether the result was brought into the project.
    spent: float = 0.0  # What all model calls of this goal cost so far, in USD.

    def part(self, number: int) -> Part:
        return self.parts[number - 1]

    def ready(self) -> List[Part]:
        """Waiting parts whose needs are all done."""
        return [
            part
            for part in self.parts
            if part.state == WAITING
            and all(self.part(number).state == DONE for number in part.needs)
        ]

    def blocked(self) -> Set[int]:
        """Waiting parts that cannot run because a part they need failed."""
        return {
            part.number
            for part in self.parts
            if part.state == WAITING and self.ancestors(part.number) & self.failed()
        }

    def failed(self) -> Set[int]:
        return {part.number for part in self.parts if part.state == FAILED}

    def ancestors(self, number: int) -> Set[int]:
        found: Set[int] = set()
        pending = list(self.part(number).needs)
        while pending:
            current = pending.pop()
            if current not in found:
                found.add(current)
                pending.extend(self.part(current).needs)
        return found

    def last(self) -> List[Part]:
        """The parts that no other part needs: together they hold the work of all."""
        needed = {number for part in self.parts for number in part.needs}
        return [part for part in self.parts if part.number not in needed]

    def finished(self) -> bool:
        return all(part.state == DONE for part in self.parts)


def extract(text: str) -> Any:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise PartsError("The plan is not a JSON object with a list of parts")
    try:
        return json.loads(text[start : end + 1])
    except ValueError as exc:
        raise PartsError("The plan is not a JSON object with a list of parts") from exc


def _file(number: int, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PartsError("Part {number} names a file that is not a text", number=number)
    text = value.strip().replace("\\", "/")
    path = PurePosixPath(text)
    if path.is_absolute() or ".." in path.parts or ":" in text or text.startswith("~"):
        raise PartsError(
            "Part {number} names a file outside the project: {file}", number=number, file=text
        )
    return str(path)


def _needs(number: int, value: Any, count: int) -> Tuple[int, ...]:
    if not isinstance(value, list):
        raise PartsError("The needs of part {number} must be a list of part numbers", number=number)
    found = set()
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or not 1 <= item <= count:
            raise PartsError("Part {number} needs a part that does not exist", number=number)
        if item == number:
            raise PartsError("Part {number} needs itself", number=number)
        found.add(item)
    return tuple(sorted(found))


def parse_plan(text: str) -> List[Part]:
    """The parts of a model's answer, checked for form, numbers and needs; needs are not added."""
    data = extract(text)
    items = data.get("parts") if isinstance(data, dict) else None
    if not isinstance(items, list) or not MIN_PARTS <= len(items) <= MAX_PARTS:
        raise PartsError("A plan has from {low} to {high} parts", low=MIN_PARTS, high=MAX_PARTS)
    parts = []
    for number, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise PartsError("Part {number} is not an object", number=number)
        title = item.get("title")
        task = item.get("task")
        if not isinstance(title, str) or not title.strip():
            raise PartsError("Part {number} has no title", number=number)
        if not isinstance(task, str) or not task.strip():
            raise PartsError("Part {number} has no task", number=number)
        files = item.get("files", [])
        if not isinstance(files, list) or len(files) > MAX_FILES:
            raise PartsError("Part {number} names too many files or not a list", number=number)
        parts.append(
            Part(
                number=number,
                title=title.strip()[:MAX_TITLE],
                task=task.strip()[:MAX_TASK],
                files=tuple(_file(number, value) for value in files),
                needs=_needs(number, item.get("needs", []), len(items)),
            )
        )
    _order(parts)  # Refuses a cycle.
    return parts


def _order(parts: List[Part]) -> List[int]:
    """An order in which every part comes after the parts it needs; a cycle is refused."""
    left = {part.number: set(part.needs) for part in parts}
    order: List[int] = []
    while left:
        ready = sorted(number for number, needs in left.items() if not needs)
        if not ready:
            first, second = sorted(left)[:2]
            raise PartsError(
                "Parts {first} and {second} need each other", first=first, second=second
            )
        order.append(ready[0])
        del left[ready[0]]
        for needs in left.values():
            needs.discard(ready[0])
    return order


def _touches(first: str, second: str) -> bool:
    if "." in (first, second):
        return True
    return first == second or first.startswith(second + "/") or second.startswith(first + "/")


def _share_files(first: Part, second: Part) -> bool:
    # A part that names no file may touch any, so it is kept apart from the others.
    if not first.files or not second.files:
        return True
    return any(_touches(a, b) for a in first.files for b in second.files)


def serialize(parts: List[Part]) -> List[Part]:
    """Adds a need between two parts that name the same file and have no need between them."""
    order = _order(parts)
    for index, first in enumerate(order):
        for second in order[index + 1 :]:
            earlier, later = parts[first - 1], parts[second - 1]
            if _share_files(earlier, later) and first not in _ancestors(parts, second):
                later.needs = tuple(sorted(set(later.needs) | {first}))
    return parts


def _ancestors(parts: List[Part], number: int) -> Set[int]:
    found: Set[int] = set()
    pending = list(parts[number - 1].needs)
    while pending:
        current = pending.pop()
        if current not in found:
            found.add(current)
            pending.extend(parts[current - 1].needs)
    return found


def make_plan(goal: str, parts: List[Part], budget: float, now: float) -> Plan:
    key = hashlib.sha256(f"{goal}\0{now}".encode("utf-8")).hexdigest()[:8]
    return Plan(goal=goal, key=key, parts=serialize(parts), created=now, budget=budget)


def state_file(root: Path) -> Path:
    key = hashlib.sha256(str(Path(root).resolve()).encode("utf-8")).hexdigest()
    return config_root() / STATE_FOLDER / f"{key[:32]}.json"


def save(root: Path, plan: Plan) -> None:
    path = state_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "goal": plan.goal,
        "key": plan.key,
        "created": plan.created,
        "budget": plan.budget,
        "brought": plan.brought,
        "parts": [
            {
                "number": part.number,
                "title": part.title,
                "task": part.task,
                "files": list(part.files),
                "needs": list(part.needs),
                "state": part.state,
                "reason": part.reason,
                "worktree": part.worktree,
                "commit": part.commit,
                "session": part.session,
                "pid": part.pid,
                "model": part.model,
                "questions": part.questions,
                "checks": part.checks,
                "rejoined": part.rejoined,
                "last_points": part.last_points,
                "told": part.told,
            }
            for part in plan.parts
        ],
        "spent": plan.spent,
    }
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, path)


def load(root: Path) -> Optional[Plan]:
    try:
        data = json.loads(state_file(root).read_text(encoding="utf-8"))
        parts = [
            Part(
                number=int(item["number"]),
                title=str(item["title"]),
                task=str(item["task"]),
                files=tuple(str(value) for value in item["files"]),
                needs=tuple(int(value) for value in item["needs"]),
                state=str(item["state"]),
                reason=str(item.get("reason", "")),
                worktree=str(item.get("worktree", "")),
                commit=str(item.get("commit", "")),
                session=str(item.get("session", "")),
                pid=int(item.get("pid", 0)),
                model=str(item.get("model", "")),
                questions=int(item.get("questions", 0)),
                checks=int(item.get("checks", 0)),
                rejoined=bool(item.get("rejoined", False)),
                last_points=str(item.get("last_points", "")),
                told=[str(words) for words in item.get("told", [])],
            )
            for item in data["parts"]
        ]
        plan = Plan(
            goal=str(data["goal"]),
            key=str(data["key"]),
            parts=parts,
            created=float(data.get("created", 0.0)),
            budget=float(data.get("budget", 0.0)),
            brought=bool(data.get("brought", False)),
            spent=float(data.get("spent", 0.0)),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None
    for part in plan.parts:
        # A part whose process ended while it worked is not working any more.
        if (
            part.state == WORKING
            and part.pid != os.getpid()
            and not (part.pid > 0 and pid_alive(part.pid))
        ):
            part.state, part.reason, part.pid = FAILED, STOPPED, 0
    return plan


def at_work_elsewhere(plan: Optional[Plan]) -> bool:
    """Whether another console works on these parts now."""
    return plan is not None and any(
        part.state == WORKING and part.pid != os.getpid() for part in plan.parts
    )
