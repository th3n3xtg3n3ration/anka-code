# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The /publish command: a folder of the project as a live page, after a yes; and taking pages down."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

from anka.cli.language import t
from anka.execution import publish

if TYPE_CHECKING:
    from anka.cli.shell import AnkaInteractiveShell

USAGE = "/publish [list | FOLDER OWNER/REPO | down PAGE]"


async def command(shell: "AnkaInteractiveShell", argument: str) -> None:
    words = argument.split()
    try:
        if not words or words == ["list"]:
            for page in publish.load_pages().values():
                shell.console.print(
                    f"{page['id']} · {page['repo']} · {page['state']} · {page['url']}",
                    markup=False,
                    highlight=False,
                )
            return
        if words[0] == "down":
            if len(words) != 2:
                raise RuntimeError(t("Usage: {usage}", usage="/publish down PAGE"))
            if not await shell._yes(
                t("Take the page {page} down? Anyone who has the link loses it.", page=words[1])
            ):
                shell.console.print(f"[dim]{t('Nothing was taken down.')}[/dim]")
                return
            record = await asyncio.to_thread(publish.take_down, words[1], True)
            shell.console.print(
                f"{record['id']} · {record['state']}", markup=False, highlight=False
            )
            return
        if len(words) != 2:
            raise RuntimeError(t("Usage: {usage}", usage=USAGE))
        folder = Path(words[0]).expanduser()
        if not folder.is_absolute():
            folder = shell.root_path / folder
        site = await asyncio.to_thread(publish.survey, folder)
        if not await shell._yes(site.question(words[1])):
            shell.console.print(f"[dim]{t('Nothing was published.')}[/dim]")
            return
        record = await asyncio.to_thread(
            publish.publish, site, words[1], True, site.digest, approvals_root=shell.root_path
        )
        shell.console.print(f"✓ {record['url']} · {record['id']}", markup=False, highlight=False)
    except publish.PublishError as exc:
        raise RuntimeError(str(exc)) from exc
