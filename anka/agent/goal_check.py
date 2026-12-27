# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A checkable goal: one sentence, and one command that fails now and passes when it is done.

The command is refused where the danger rules refuse a command, and it is run once, in the
sandbox that the caller gives, to show that it fails today. A command that passes already
proves nothing and is refused.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from anka.agent.danger import refusal
from anka.cli.language import t

MAX_SENTENCE = 200


@dataclass(frozen=True)
class Goal:
    sentence: str
    command: str


@dataclass(frozen=True)
class Proof:
    ok: bool
    reason: str


def parse_goal(reply: str) -> Optional[Goal]:
    """Read GOAL and COMMAND lines; each must be one line and not empty."""
    sentence = command = ""
    for line in (reply or "").splitlines():
        key, _, value = line.partition(":")
        key, value = key.strip().upper(), value.strip()
        if key == "GOAL" and not sentence:
            sentence = value
        elif key == "COMMAND" and not command:
            command = value
    if not sentence or not command or len(sentence) > MAX_SENTENCE:
        return None
    if "\n" in sentence or "\r" in sentence or "\n" in command or "\r" in command:
        return None
    return Goal(sentence=sentence, command=command)


def prove_fails(goal: Goal, run: Callable[[str], int], root: Optional[str] = None) -> Proof:
    """Run the command once with `run`, which returns its exit code: it must fail today."""
    why = refusal(goal.command, root)
    if why:
        return Proof(False, t("The command is refused: {why}", why=why))
    code = run(goal.command)
    if code == 0:
        return Proof(False, t("The command already passes, so it does not check the goal"))
    return Proof(True, t("The command fails now, as it should"))
