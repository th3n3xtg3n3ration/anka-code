# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""anka packages check, and /packages in the console: look at every package of this project."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, List, Tuple

import typer
from rich.text import Text

from anka.agent import packages
from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import Option
from anka.cli.ui.style import printable

NONE_FOUND = "No lock file or pinned requirements with package names were found here."
NO_IMITATION = "No name in the lock files looks like a well-known one."


def _known(review: packages.Review) -> List[str]:
    """What osv.dev said, in lines. What could not be checked is said, and never called safe."""
    lines = packages.Review(holes=review.holes).lines()
    checked = len(review.new) - len(review.unchecked)
    if checked > 0 and not review.holes:
        lines.append(
            t("osv.dev lists no known holes for these packages. That does not mean they are safe.")
        )
    if review.unchecked:
        shown = ", ".join(review.unchecked[:10]) + (" …" if len(review.unchecked) > 10 else "")
        lines.append(t("Not checked: {what}", what=shown))
    return lines


def check_command(yes: bool, root: Path) -> None:
    """Show look-alike names offline; then, after asking, what osv.dev knows about each one."""
    entries = packages.lock_entries(root)
    pairs = plugin_packages()
    entries = entries + [install for install, _plugin in pairs]
    if not entries:
        typer.echo(t(NONE_FOUND))
        return
    review = packages.review_names(entries, set())
    for line in review.lines() or [t(NO_IMITATION)]:
        typer.echo(line)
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
    checked = packages.check_review(review)
    for line in _known(checked):
        typer.echo(line)
    for name in refused_plugins(checked, pairs):
        typer.echo(t("Plugin {name} starts a known bad package: refused.", name=name))
        if typer.confirm(t("Switch off the servers of plugin {name}?", name=name), default=False):
            switch_off([name])
            typer.echo(t("The servers of plugin {name} are off.", name=name))


def plugin_packages() -> List[Tuple[Any, str]]:
    """The packages that installed plugins start for their MCP servers, with the plugin's name."""
    from anka.agent import plugins

    found: List[Tuple[Any, str]] = []
    for plugin in plugins.installed():
        found += plugins.package_installs(plugin)
    return found


def refused_plugins(review: packages.Review, pairs: List[Tuple[Any, str]]) -> List[str]:
    """The plugins whose package is a known piece of malware: their names, for the offer to switch off."""
    names = []
    for install, plugin in pairs:
        prefix = f"{install.ecosystem} {install.name}"
        for key, holes in review.holes.items():
            if key.startswith(prefix) and any(
                hole.ident.startswith(packages.MALWARE) for hole in holes
            ):
                names.append(plugin)
                break
    return sorted(set(names))


def switch_off(names: List[str]) -> None:
    """Turn off the MCP servers of the named plugins: their approval is taken back, nothing is deleted."""
    from anka.agent import plugins, project_servers

    for plugin in plugins.installed():
        if plugin.name in names:
            project_servers.approve(plugin.folder, "")


async def command(shell: Any, _argument: str) -> None:
    """/packages: the same in the console; nothing is sent before a yes."""
    entries = await asyncio.to_thread(packages.lock_entries, shell.root_path)
    pairs = await asyncio.to_thread(plugin_packages)
    entries = entries + [install for install, _plugin in pairs]
    if not entries:
        shell.console.print(Text(t(NONE_FOUND), LOOK.muted))
        return
    review = packages.review_names(entries, set())
    for line in review.lines():
        shell.console.print(Text(printable(line), LOOK.warn))
    if not review.similar:
        shell.console.print(Text(t(NO_IMITATION), LOOK.muted))
    question = t(
        "Ask osv.dev about {count} packages? Their names and versions are sent, nothing else.",
        count=min(len(entries), packages.MAX_CHECKED),
    )
    options = [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")]
    if not await shell.screen.choose_async(question, options, ""):
        shell.console.print(Text(t("Nothing was sent."), LOOK.muted))
        return
    with shell._beside(t("Asking osv.dev")):
        review = await asyncio.to_thread(packages.check_review, review)
    for line in _known(review):
        shell.console.print(Text(printable(line), LOOK.warn if review.holes else LOOK.muted))
    for name in refused_plugins(review, pairs):
        shell.console.print(
            Text(t("Plugin {name} starts a known bad package: refused.", name=name), LOOK.bad)
        )
        picked = await shell.screen.choose_async(
            t("Switch off the servers of plugin {name}?", name=name),
            [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")],
            "",
        )
        if picked:
            switch_off([name])
            shell.console.print(
                Text(t("The servers of plugin {name} are off.", name=name), LOOK.good)
            )
