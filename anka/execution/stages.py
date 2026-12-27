# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Long work in stages: each stage starts a fresh conversation with the plan and the notes of the
last stage, both cut to a share of the window. Progress is written after each stage, so a run
that is stopped at any point goes on from the last stage that was saved.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from anka.workspace import atomic_write

STATE = "state.json"
# Share of the model's window that the plan and the notes may take, each.
SHARE = 0.2
CHARS_PER_TOKEN = 4


def parse_stages(plan: str) -> List[str]:
    """The stages of a plan: each `## Stage` heading starts one, with its text under it."""
    stages: List[str] = []
    for line in (plan or "").splitlines():
        if line.startswith("## Stage"):
            stages.append(line + "\n")
        elif stages:
            stages[-1] += line + "\n"
    return stages


def cut(text: str, limit: int) -> str:
    """At most `limit` characters; the cut is marked, so the model knows it is not all."""
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 40)] + "\n[cut to fit the window]\n"


def budget(window_tokens: int) -> int:
    return max(200, int(window_tokens * SHARE * CHARS_PER_TOKEN))


def prompt_for(stage: str, notes: str, window_tokens: int) -> str:
    """A fresh start: this stage's text and the cut notes of the last stage, nothing more."""
    limit = budget(window_tokens)
    return (
        f"Do this stage only:\n{cut(stage, limit)}\nNotes of the last stage:\n{cut(notes, limit)}"
    )


class StageRun:
    """The saved progress of one plan: how many stages are done, and the notes after them."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.path = folder / STATE

    def load(self) -> Tuple[int, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return int(data["done"]), str(data["notes"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0, ""  # Missing or damaged: start from the first stage, as a fresh run.

    def save(self, done: int, notes: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        data = json.dumps({"done": done, "notes": notes}, ensure_ascii=False)
        atomic_write(self.path, data.encode("utf-8"))


def run_stages(
    plan: str,
    folder: Path,
    run_stage: Callable[[str], str],
    window_tokens: int = 128_000,
    checkpoint: Optional[Callable[[str], None]] = None,
) -> int:
    """Run the stages that are not done yet; return how many stages are done in the end.

    `checkpoint` is called at each point where a stop would lose nothing: the start of a stage
    and the moment after its notes are read, before they are saved."""
    stages = parse_stages(plan)
    saved = StageRun(folder)
    done, notes = saved.load()
    for index in range(min(done, len(stages)), len(stages)):
        if checkpoint is not None:
            checkpoint("start")
        notes = run_stage(prompt_for(stages[index], notes, window_tokens))
        if checkpoint is not None:
            checkpoint("end")
        saved.save(index + 1, notes)
        done = index + 1
    return min(done, len(stages))
