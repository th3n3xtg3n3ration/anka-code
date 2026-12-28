# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""How one part is worked and checked until the lead accepts it, or it is failed.

A part is worked by its own model. When the lead sends it back, it works on the points, at most
the setting's count of times. Then another worker model tries once, and then the lead's own
model, each followed by a check. Nothing here is decided by a model alone: the tests and the
platform's checks come first, and the lead's answer cannot pass a failing test.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, List, Tuple

from anka.agent import lead
from anka.agent import parts as plans
from anka.agent.parts import Part, Plan
from anka.agent.steering import Steering
from anka.cli import lead_run
from anka.cli.language import t
from anka.cli.lead_run import Lead
from anka.cli.ui.palette import LOOK

# Work on one part, with the points to act on: (model, points) -> (ok, reason, its copy's path).
Work = Callable[[str, str], Awaitable[Tuple[bool, str, Any]]]


@dataclass
class Run:
    """What one run of /parts uses for its lead: the words of the person, and the lead's calls."""

    steering: Steering
    lead: Lead
    plan: Plan
    workers: List[str] = field(default_factory=list)


def _short(points: str) -> str:
    return lead.clip(points.replace("\n", "; "), 90)


async def build(shell: Any, plan: Plan, part: Part, run: Run, work: Work) -> Tuple[bool, str]:
    """Work the part, check it, and send it back as often as the lead asks; then the next model."""
    lead_model = shell._model_name()
    first = part.model or lead_model
    last = ""
    for model in lead.chain(first, run.workers, lead_model):
        allowed = run.lead.reworks if model == first else 0
        for _attempt in range(allowed + 1):
            if not run.lead.room():
                return False, t("The money of the goal is used up")
            part.model = model
            plans.save(shell.root_path, plan)
            ok, reason, path = await work(model, part.last_points)
            if not ok:
                return False, reason
            verdict = await run.lead.check(part, path, part.commit, shell.cfg.validation)
            if verdict.stop:
                return False, verdict.stop
            if verdict.ok:
                part.last_points = ""
                return True, verdict.proof
            last = "\n".join(verdict.points) or t("The lead did not accept the part")
            part.checks += 1
            part.last_points = last
            plans.save(shell.root_path, plan)
            lead_run.say(
                shell,
                t("Part {number} goes back: {points}", number=part.number, points=_short(last)),
                LOOK.warn,
            )
    return False, t("The lead did not accept the part: {points}", points=_short(last))
