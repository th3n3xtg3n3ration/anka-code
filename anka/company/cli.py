# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The `anka audit` and `anka company` commands."""

from __future__ import annotations

import pydoc
from pathlib import Path
from typing import List, Optional

import typer

from anka.cli.language import t
from anka.company import approvals, audit, brand, console, rules, shared

audit_app = typer.Typer(
    help="Check and export the audit log of every action.", no_args_is_help=True
)
team_app = typer.Typer(
    help="One shared setup of rules, skills, recipes and notes that everyone reads.",
    no_args_is_help=True,
)
company_app = typer.Typer(
    help="Show which computer and company rules are in use.", no_args_is_help=True
)
TARGET = typer.Argument(..., help="A new file to write the log to.")


def audit_lines(report: Optional[audit.Report] = None) -> list:
    """The sentences about the audit log: whole, or each problem and how many there are."""
    report = report if report is not None else audit.check()
    if report.ok:
        return [
            t(
                "The audit log is complete: {count} lines, none changed or cut off.",
                count=report.lines,
            )
        ]
    return [
        *report.problems,
        t("The audit log has problems: {count} found.", count=len(report.problems)),
    ]


def _print_report(report: audit.Report) -> None:
    for line in audit_lines(report):
        typer.echo(line)


@audit_app.command("check")
def check() -> None:
    """Say whether the audit log is whole."""
    report = audit.check()
    _print_report(report)
    if not report.ok:
        raise typer.Exit(1)


@audit_app.command("export")
def export(target: Path = TARGET) -> None:
    """Copy the audit log to a new file, checked first."""
    try:
        report = audit.export(target)
    except FileExistsError:
        typer.echo(t("That file exists already. Choose a new name."))
        raise typer.Exit(1) from None
    typer.echo(t("Written to {path}.", path=str(target)))
    _print_report(report)
    if not report.ok:
        raise typer.Exit(1)


def status_lines() -> list:
    """What `anka company status` and `anka doctor` say about the rules, one sentence each."""
    reading = rules.reading_for_run()
    try:
        lines = [t("Rules folder: {path}", path=str(rules.machine_folder()))]
    except rules.RulesError:
        lines = []  # The reason is in the reading's errors below.
    if not reading.layers and not reading.notes and not reading.errors:
        lines.append(t("No computer or company rules are set."))
    lines += [t("In use: {source} rules.", source=t(layer.source)) for layer in reading.layers]
    lines += reading.notes
    lines += approvals.describe(Path.cwd())
    lines += brand.lines()
    lines += [
        t("Work stops until this is mended: {problem}", problem=error) for error in reading.errors
    ]
    return lines


@company_app.command("status")
def status() -> None:
    """Show the computer and company rules that are in use, and any that are refused."""
    for line in status_lines():
        typer.echo(line)


YES_OPTION = typer.Option(False, "--yes", help="Approve without asking once more.")
KEY_OPTION = typer.Option(..., "--key", help="Your own key file; only ssh-keygen reads it.")
DIGEST_ARG = typer.Argument(..., help="The change digest that Anka showed.")
SHARE_PATH = typer.Argument(..., help="The shared folder or checkout.")
SHARE_DIGEST = typer.Argument(..., help="The digest that Anka showed.")


def approve(
    digest: str = DIGEST_ARG,
    key: Path = KEY_OPTION,
    yes: bool = YES_OPTION,
) -> None:
    """Say yes to one change, by its digest, with your own key; it shows the diff and asks once."""
    root = Path.cwd()
    try:
        if not yes:
            pydoc.pager(approvals.review(root, digest.strip().lower()))
            typer.confirm(t("Approve this change?"), abort=True)
        target = approvals.sign(root, digest.strip().lower(), key.expanduser())
    except approvals.ApprovalError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from None
    except typer.Abort:
        typer.echo(t("Nothing was approved."))
        raise typer.Exit(1) from None
    typer.echo(t("Approved. Kept in {path}.", path=str(target)))


def _share_lines(current: shared.Status) -> List[str]:
    return console.share_lines(current)


@team_app.command("use")
def share_use(path: Path = SHARE_PATH) -> None:
    """Name the shared folder; its files count only after you accept them."""
    try:
        shared.use(path)
    except shared.SharedError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from None
    for line in _share_lines(shared.status()):
        typer.echo(line)
    typer.echo(t("Accept the digest above with: anka team accept DIGEST"))


@team_app.command("status")
def share_status() -> None:
    """Show the shared folder and what changed since you accepted it."""
    try:
        current = shared.status()
    except shared.SharedError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from None
    for line in _share_lines(current):
        typer.echo(line)


@team_app.command("accept")
def share_accept(digest: str = SHARE_DIGEST) -> None:
    """Accept what is in the shared folder now, by its digest."""
    try:
        current = shared.accept(digest)
    except shared.SharedError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from None
    for line in _share_lines(current):
        typer.echo(line)


def build_team() -> typer.Typer:
    """The `anka share` commands, added to the main app by main.py."""
    return team_app


def build_audit() -> typer.Typer:
    """The `anka audit` commands, added to the main app by main.py."""
    return audit_app


def build_company() -> typer.Typer:
    """The `anka company` commands, added to the main app by main.py."""
    return company_app
