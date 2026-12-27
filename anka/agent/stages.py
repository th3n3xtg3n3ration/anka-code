# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Long work in stages: each stage starts a fresh conversation and reads only the plan and the notes
of the stage before it.

The plan is a file of the user's (``STAGES.md``): 2 to 8 headings, each with an ``Aim:`` line and a
``Proves:`` command. A stage counts as done only when its command exits 0 (the goal loop checks it
after each turn). The state is written before each stage starts and after it ends, so a run that is
killed goes on at the open stage; the open stage keeps the checkpoints it made before, so that
``/stages undo N`` can take a whole stage back.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional, Sequence

from anka.agent import asks
from anka.cli.language import t
from anka.workspace import atomic_write, config_root

MIN_STAGES = 2
MAX_STAGES = 8
MAX_TEXT = 300
# The notes of the last stage go into the next request; the cap keeps them well inside any window.
MAX_NOTES = 3000
DEFAULT_FILE = "STAGES.md"
MAX_PLAN_BYTES = 20_000
HEADING = re.compile(r"^##\s+(.+?)\s*$")


class StageError(RuntimeError):
    pass


@dataclass(frozen=True)
class Stage:
    title: str
    aim: str
    command: str
    ask: bool = False  # A "[ask]" mark on its heading: it waits for the user's yes.


@dataclass
class State:
    plan_hash: str
    current: int = 0
    # Per finished stage: its notes and the checkpoints its turns made.
    done: Dict[str, Dict[str, object]] = field(default_factory=dict)
    # The stage that was running when the run stopped: its checkpoints before it started.
    open: Optional[Dict[str, object]] = None


def parse(text: str) -> List[Stage]:
    """The stages of a plan file; refuses a plan that is not 2 to 8 complete stages."""
    stages: List[Stage] = []
    title: Optional[str] = None
    aim = command = ""

    marked = False

    def close() -> None:
        nonlocal title, aim, command, marked
        if title is not None:
            stages.append(Stage(title, aim, command, marked))
        title, aim, command, marked = None, "", "", False

    for line in text.splitlines():
        heading = HEADING.match(line)
        if heading:
            close()
            title, marked = asks.split_mark(heading.group(1))
        elif title is not None and line.lower().startswith("aim:"):
            aim = line[4:].strip()
        elif title is not None and line.lower().startswith("proves:"):
            command = line[7:].strip()
    close()
    for stage in stages:
        if not stage.aim or not stage.command:
            raise StageError(
                t("Every stage needs an Aim: line and a Proves: line: {title}", title=stage.title)
            )
        if len(stage.aim) > MAX_TEXT or len(stage.command) > MAX_TEXT:
            raise StageError(t("A stage line is too long: {title}", title=stage.title))
    if not MIN_STAGES <= len(stages) <= MAX_STAGES:
        raise StageError(
            t(
                "A plan has {low} to {high} stages; this one has {count}",
                low=MIN_STAGES,
                high=MAX_STAGES,
                count=len(stages),
            )
        )
    return stages


def plan_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def request_for(stages: Sequence[Stage], index: int, notes: str) -> str:
    """What the fresh conversation of one stage reads: the plan's headings, this stage, and the last notes."""
    stage = stages[index]
    lines = [
        t(
            "Stage {number} of {total}: {title}",
            number=index + 1,
            total=len(stages),
            title=stage.title,
        ),
        t("Aim: {aim}", aim=stage.aim),
        t("The plan, for orientation:"),
    ]
    lines += [f"  {item.title}" for item in stages]
    if notes:
        lines += [t("Notes of the stage before (what it changed and why):"), notes[-MAX_NOTES:]]
    lines.append(
        t("Only this stage is your job; the later stages come in their own conversations.")
    )
    return "\n".join(lines)


def state_file(root_key: str) -> Path:
    return config_root() / "stages" / f"{root_key}.json"


def load(path: Path, plan_text: str) -> State:
    """The saved state of this plan; a changed plan starts again from the first stage."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    digest = plan_hash(plan_text)
    if not isinstance(data, dict) or data.get("plan_hash") != digest:
        return State(plan_hash=digest)
    done = data.get("done") if isinstance(data.get("done"), dict) else {}
    current = data.get("current") if isinstance(data.get("current"), int) else 0
    opened = data.get("open") if isinstance(data.get("open"), dict) else None
    return State(plan_hash=digest, current=current, done=done, open=opened)


def save(path: Path, state: State) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "plan_hash": state.plan_hash,
        "current": state.current,
        "done": state.done,
        "open": state.open,
    }
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))


async def run(
    stages: Sequence[Stage],
    state: State,
    save_state: Callable[[State], None],
    new_conversation: Callable[[], Awaitable[None]],
    checkpoint_ids: Callable[[], List[str]],
    notes_of: Callable[[], str],
    go: Callable[[int, str], Awaitable[bool]],
    gate: Optional[Callable[[int, Stage], Awaitable[bool]]] = None,
) -> bool:
    """Run the stages from the open one. ``go`` runs one stage and says whether its command passed.

    ``gate`` says whether a stage may start: a stage marked "[ask]" waits for a yes first. A stage
    that does not start, or does not pass, stops the run; the state says where.
    Returns True when every stage passed.
    """
    for index in range(state.current, len(stages)):
        if str(index) in state.done:
            continue
        if gate is not None and not await gate(index, stages[index]):
            state.current = index  # The open attempt, if any, keeps its checkpoints.
            save_state(state)
            return False
        if state.open is None or state.open.get("index") != index:
            # The baseline is the checkpoints before the stage's first attempt; a resumed attempt keeps it.
            state.open = {"index": index, "before": checkpoint_ids()}
        state.current = index
        save_state(state)
        await new_conversation()
        notes = ""
        if index > 0 and str(index - 1) in state.done:
            notes = str(state.done[str(index - 1)].get("notes", ""))
        passed = await go(index, request_for(stages, index, notes))
        if not passed:
            save_state(state)
            return False
        before = set(state.open.get("before", []))  # type: ignore[arg-type]
        made = [name for name in checkpoint_ids() if name not in before]
        state.done[str(index)] = {"notes": notes_of()[-MAX_NOTES:], "checkpoints": made}
        state.open = None
        state.current = index + 1
        save_state(state)
    return True


def undo_list(state: State, number: int) -> List[str]:
    """The checkpoints of a finished stage and of every later finished one: they built on it."""
    if str(number - 1) not in state.done:
        raise StageError(t("Stage {number} is not finished", number=number))
    found: List[str] = []
    for index in sorted(int(key) for key in state.done if int(key) >= number - 1):
        found += [str(name) for name in state.done[str(index)].get("checkpoints", [])]
    return found


def forget(state: State, number: int) -> None:
    """Stage ``number`` and the later ones are open again: they run from there on the next start."""
    for key in [key for key in state.done if int(key) >= number - 1]:
        del state.done[key]
    state.current = min(state.current, number - 1)
    state.open = None
