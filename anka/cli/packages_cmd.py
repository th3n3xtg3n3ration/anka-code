# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""anka packages check: look at every package of this project's lock files, once."""

from __future__ import annotations

from pathlib import Path

import typer

from anka.agent import packages
from anka.cli.language import t


def check_command(yes: bool, root: Path) -> None:
    """Show look-alike names offline; then, after asking, what osv.dev knows about each one."""
    entries = packages.lock_entries(root)
    if not entries:
        typer.echo(t("No lock file or pinned requirements with package names were found here."))
        return
    review = packages.review_names(entries, set())
    for line in review.lines():
        typer.echo(line)
    if not review.similar:
        typer.echo(t("No name in the lock files looks like a well-known one."))
    typer.echo(
        t(
            "To check {count} packages, the name and version of each one are sent to "
            "api.osv.dev, one request each, with a 10 second limit. Nothing else is sent.",
            count=min(len(entries), packages.MAX_CHECKED),
        )
    )
    if not yes and not typer.confirm(t("Send them now?"), default=False):
        typer.echo(t("Nothing was sent."))
        return
    review = packages.check_review(review)
    for key, holes in review.holes.items():
        for hole in holes[:5]:
            typer.echo(
                t(
                    "Known hole in {package}: {ident} ({severity}). Fixed in: {fixed}. {short}",
                    package=key,
                    ident=hole.ident,
                    severity=hole.severity,
                    fixed=hole.fixed or "-",
                    short=hole.short,
                )
            )
    if review.unchecked:
        for item in review.unchecked:
            typer.echo(t("Not checked: {what}", what=item))
    if not review.holes:
        typer.echo(
            t("osv.dev lists no known holes for these packages. That does not mean they are safe.")
        )
