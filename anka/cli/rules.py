# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Show the rules of deny, ask and allow, and what they say about one action."""

from __future__ import annotations

from typing import List

from rich.console import Console
from rich.text import Text

from anka.agent.policy import HIDDEN, NARROWED, UNCLEAR, Policy, Rule, Verdict, take_apart
from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import pad, printable


def _color(level: str) -> str:
    return {"deny": LOOK.bad, "ask": LOOK.warn, "allow": LOOK.good}.get(level, LOOK.muted)


def _named(rule: Rule) -> str:
    return f"{printable(rule.text)}  ({t(rule.source)})"


def render_rules(console: Console, policy: Policy, settings: str) -> None:
    """List every rule with the place it comes from, the strongest first."""
    if not policy.rules and not policy.only:
        text = t("No rules yet. They go under permissions: in {path}", path=settings)
        console.print(Text(text, LOOK.muted))
    for level in ("deny", "ask", "allow"):
        for rule in (rule for rule in policy.rules if rule.level == level):
            console.print(Text.assemble((f"{pad(t(level), 6)} ", _color(level)), _named(rule)))
    for rule in policy.only:
        console.print(Text.assemble((f"{pad(t('only'), 6)} ", LOOK.warn), _named(rule)))
    if policy.ignored:
        names = printable(", ".join(policy.ignored))
        console.print(
            Text(t("Ignored, a project cannot allow itself anything: {rules}", rules=names)),
            style=LOOK.warn,
        )


def explain(verdict: Verdict) -> List[Text]:
    """Say what would happen, and which rule decides."""
    rule = _named(verdict.rule) if verdict.rule is not None else ""
    if verdict.why == NARROWED:
        lines = [t("Refused: --allow names all that may happen, and this is not in it")]
    elif verdict.why == UNCLEAR:
        lines = [
            t("Asked each time: the command cannot be taken apart with certainty"),
            t("This rule may apply: {rule}", rule=rule),
        ]
    elif verdict.level == "deny":
        lines = [t("Refused by the rule {rule}", rule=rule)]
    elif verdict.level == "ask":
        lines = [t("Asked each time, because of the rule {rule}", rule=rule)]
    elif verdict.level == "allow":
        lines = [t("No question, because of the rule {rule}", rule=rule)]
    else:
        lines = [t("No rule speaks about this. The mode decides, as without rules.")]
    if verdict.why == HIDDEN:
        lines.append(t("The words of the rule stand in text that would be run as code."))
    if verdict.level == "ask":
        lines.append(t("Where nobody can answer (anka run, anka work, the API), it is refused."))
    if verdict.level == "allow":
        lines.append(t("Unattended work keeps its limits: nothing leaves the sandbox there."))
    first = Text(lines[0], _color(verdict.level))
    return [first, *(Text(f"  {line}", LOOK.muted) for line in lines[1:])]


def parts_of(command: str) -> List[str]:
    """The commands Anka sees in a shell text; each is held against the rules."""
    return [printable(" ".join(words)) for words in take_apart(command).tried]
