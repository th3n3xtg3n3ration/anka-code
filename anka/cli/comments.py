# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""How `anka comments` and `/comments` show what was asked and what became of it."""

from __future__ import annotations

from typing import Iterable

from rich.console import Console
from rich.text import Text

from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable
from anka.pull_comments import Item, PullComments

SHOWN_NAMES = 10
EXCERPT = 70


def show_found(console: Console, found: PullComments, option: str) -> None:
    """List what will be worked on; ``option`` is how the user includes everybody."""
    console.print(
        Text.assemble(
            (t("Pull request {number}", number=found.number), f"bold {LOOK.accent}"),
            f" {printable(found.title)}",
        )
    )
    console.print(Text(printable(found.address), LOOK.muted))
    for warning in _differences(found):
        console.print(Text(f"! {warning}", LOOK.warn))
    console.print()
    for number, item in enumerate(found.items, 1):
        said = " ".join(printable(item.comments[0].text).split())
        excerpt = said if len(said) <= EXCERPT else f"{said[:EXCERPT]}…"
        console.print(
            Text.assemble(
                (f"[{number}] ", LOOK.accent),
                (_title(item), "bold"),
                (f"  ({t('outdated')})" if item.outdated else "", LOOK.warn),
                (f"  @{printable(item.comments[0].author)}: {excerpt}", LOOK.muted),
            )
        )
    if not found.items:
        console.print(t("Nothing is open in the review of this pull request."))
    if found.waiting:
        text = t(
            "{count} more did not fit. Resolve the finished ones on GitHub, then start again.",
            count=found.waiting,
        )
        console.print(Text(f"! {text}", LOOK.warn))
    if found.left_out:
        names = [f"@{printable(name)}" for name in found.left_out]
        more = " …" if len(names) > SHOWN_NAMES else ""
        text = t(
            "Left out: {count} from people who are not shown as members of this project "
            "({names}). {option} includes them.",
            count=sum(found.left_out.values()),
            names=", ".join(names[:SHOWN_NAMES]) + more,
            option=option,
        )
        console.print(Text(f"! {text}", LOOK.warn))
    console.print()


def show_answers(console: Console, found: PullComments, said: Iterable[str]) -> None:
    """Show for every item what the model says became of it, so that the user can answer."""
    answers = found.answers(said)
    console.print()
    console.print(Text(t("What Anka says about each comment"), "bold"))
    for number, item in enumerate(found.items, 1):
        answer = answers.get(number)
        console.print(
            Text.assemble(
                (f"[{number}] ", LOOK.accent),
                (_title(item), "bold"),
                (f"  @{printable(item.comments[0].author)}", LOOK.muted),
            )
        )
        if answer:
            console.print(Text(f"    {printable(answer)}"))
        else:
            console.print(Text(f"    {t('Anka did not say; look at it yourself')}", LOOK.warn))
    console.print(Text(t("Nothing was posted, resolved, or pushed."), LOOK.muted))


def _title(item: Item) -> str:
    if item.kind == "thread":
        return printable(item.place)
    return t("Review") if item.kind == "review" else t("Comment")


def _differences(found: PullComments) -> Iterable[str]:
    if found.missing is None or found.extra is None:
        yield t(
            "Your branch and the pull request have different commits. `git fetch` and `git status` "
            "show how they differ; changes may not fit."
        )
        return
    if found.missing:
        yield t(
            "Your branch lacks commits of the pull request: {count}. Get them with `git pull` "
            "first, or the changes may not fit.",
            count=found.missing,
        )
    if found.extra:
        yield t(
            "Your branch has commits that the pull request lacks: {count}. The reviewers have not "
            "seen them.",
            count=found.extra,
        )
