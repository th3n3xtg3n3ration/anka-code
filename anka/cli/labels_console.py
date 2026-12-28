# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/labels: writes the GitHub workflow that starts Anka by a label, after one yes."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from rich.text import Text

from anka import github_labels
from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable


async def command(shell: Any, argument: str, yes: Callable[[str], Awaitable[bool]]) -> None:
    if argument.strip():
        raise RuntimeError(t("Usage: /labels"))
    root = shell.root_path
    current = github_labels.state(root)
    if current == "same":
        shell.console.print(
            Text(t("The label workflow is already in {path}.", path=github_labels.PATH), LOOK.muted)
        )
        return
    if current == "other":
        raise RuntimeError(
            t(
                "{path} is there and is not Anka's; move it away first, then ask again",
                path=github_labels.PATH,
            )
        )
    question = t(
        "Write {path}? An issue with the label {issue} is solved, and a pull request with the label {review} is reviewed, once GitHub runs it after you commit it.",
        path=github_labels.PATH,
        issue=github_labels.ISSUE_LABEL,
        review=github_labels.REVIEW_LABEL,
    )
    if not await yes(printable(question)):
        shell.console.print(Text(t("Nothing was written."), LOOK.muted))
        return
    written = github_labels.write(root)
    shell.console.print(
        Text(
            t(
                "Written: {path}. Commit it; then add the label {issue} to an issue, or {review} to a pull request. The keys come from the repository's secrets.",
                path=written.relative_to(root),
                issue=github_labels.ISSUE_LABEL,
                review=github_labels.REVIEW_LABEL,
            ),
            LOOK.muted,
        )
    )
