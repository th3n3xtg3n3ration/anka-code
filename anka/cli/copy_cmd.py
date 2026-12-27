# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""``anka copy setup``: show, keep and try the setup that a fresh copy of the project gets."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

import typer

from anka.agent import setup_copy
from anka.cli import worktree as worktrees
from anka.cli.config.manager import ConfigError
from anka.cli.language import t
from anka.cli.worktree import WorktreeError


def show(main: Path) -> None:
    setup, patterns = setup_copy.settings(main)
    if setup:
        typer.echo(t("Setup of a copy: {commands}", commands="; ".join(setup)))
    else:
        found = setup_copy.proposal(main)
        if found:
            typer.echo(t("Proposed setup: {commands}", commands="; ".join(found)))
            typer.echo(t("Run anka copy setup --yes to keep it."))
        else:
            typer.echo(t("No setup for copies of this project"))
    if patterns:
        typer.echo(t("Files copied in: {files}", files=", ".join(patterns)))


def keep(main: Path, commands: List[str], yes: bool) -> None:
    if commands:
        setup_copy.remember(main, setup=commands)
        typer.echo(t("Kept the setup of copies: {commands}", commands="; ".join(commands)))
        return
    found = setup_copy.proposal(main)
    if not yes or not found:
        typer.echo(t("Nothing to keep: give --set or run with --yes after a proposal"))
        return
    setup_copy.remember(main, setup=found)
    typer.echo(t("Kept the setup of copies: {commands}", commands="; ".join(found)))


def try_once(main: Path) -> None:
    """Make a copy and run its setup, tell the lines; the copy stays, to be looked at or removed."""
    name = worktrees.generated_name()
    session = worktrees.start(main, name)
    note = worktrees._home(main) / f"{name}.setup.txt"
    lines = note.read_text(encoding="utf-8").splitlines() if note.exists() else []
    for line in lines or [t("No setup ran")]:
        typer.echo(line)
    typer.echo(t("The copy stays here: {folder}", folder=str(session.path)))


def _project(cwd: Path) -> Path:
    """The main folder of the repository, the same key that copies are made from; else the folder."""
    try:
        return worktrees._repository(cwd)
    except WorktreeError:
        return cwd


def setup_command(commands: Optional[List[str]], yes: bool, try_copy: bool) -> None:
    main = _project(Path.cwd())
    try:
        if commands or yes:
            keep(main, list(commands or []), yes)
        elif try_copy:
            try_once(main)
        else:
            show(main)
    except (ConfigError, WorktreeError) as exc:
        typer.echo(f"{t('Error:')} {exc}", err=True)
        raise typer.Exit(1) from exc
