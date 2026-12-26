# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Show what model requests used over time."""

from __future__ import annotations

from typing import Any, Dict, Iterable, Tuple

from rich.console import Console
from rich.table import Table
from rich.text import Text

from anka.cli.language import counted, t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable
from anka.gateway.ledger import Overview, Spending

# Below this width the tables do without the number of requests.
NARROW = 50


def cost_text(spending: Spending) -> str:
    """Format a cost; "–" is an unknown one, and "+" says that some of it is unknown."""
    cost = spending.cost_usd
    if cost is None:
        return "–"
    return f"${cost:,.4f}{'+' if spending.unpriced else ''}"


def totals(spending: Spending) -> str:
    return t("{tokens} tokens, {cost}", tokens=f"{spending.tokens:,}", cost=cost_text(spending))


def shares(seen: Overview) -> Dict[str, float]:
    """Return which part of the tokens, and of the cost if it is known, the project has."""
    found = {}
    if seen.total.tokens:
        found["tokens"] = seen.project.tokens / seen.total.tokens
    if seen.total.known_usd and not seen.total.unpriced:
        found["cost"] = seen.project.known_usd / seen.total.known_usd
    return found


def render_overview(console: Console, seen: Overview) -> None:
    """Print the spending per day, per model, and of the current project."""
    days = (seen.last - seen.first).days + 1
    heading = t("Today") if days == 1 else t("Last {count} days", count=days)
    console.print(Text(heading, style=f"bold {LOOK.accent}"))
    if seen.total.requests:
        rows = [(day.isoformat(), spending) for day, spending in seen.days.items()]
        console.print(_table(console, t("Day"), rows, seen.total))
        console.print()
        console.print(_table(console, t("Model"), seen.models.items()))
        console.print()
        console.print(_project_line(seen))
    else:
        console.print(Text(t("No requests were recorded in this time."), style=LOOK.muted))
    if seen.total.unpriced:
        note = counted(
            seen.total.unpriced,
            "– or +: the cost of {count} request is not known.",
            "– or +: the cost of {count} requests is not known.",
        )
        console.print(Text(note, style=LOOK.muted))
    if seen.incomplete:
        note = t("A month had more requests than Anka records; the real numbers are higher.")
        console.print(Text(f"! {note}", style=LOOK.warn))


def _table(
    console: Console,
    first: str,
    rows: Iterable[Tuple[str, Spending]],
    total: Any = None,
) -> Table:
    wide = console.width >= NARROW
    table = Table(box=None, padding=(0, 2, 0, 0), pad_edge=False, header_style=LOOK.muted)
    table.add_column(first, overflow="fold")
    for name in (t("Requests"), t("Tokens"), t("Cost")) if wide else (t("Tokens"), t("Cost")):
        table.add_column(name, justify="right", no_wrap=True)

    def add(name: str, spending: Spending, style: str = "") -> None:
        cells = [f"{spending.requests:,}"] if wide else []
        cells += [f"{spending.tokens:,}", cost_text(spending)]
        table.add_row(Text(printable(name)), *cells, style=style)

    for name, spending in rows:
        add(name, spending)
    if total is not None:
        add(t("Total"), total, "bold")
    return table


def _project_line(seen: Overview) -> Text:
    part = shares(seen)
    line = Text.assemble((t("This project"), "bold"), f"  {totals(seen.project)}")
    if "cost" in part:
        share = t("{share} of the cost", share=f"{part['cost']:.0%}")
    elif "tokens" in part:
        share = t("{share} of the tokens", share=f"{part['tokens']:.0%}")
    else:
        return line
    return line.append(f" · {share}", style=LOOK.muted)
