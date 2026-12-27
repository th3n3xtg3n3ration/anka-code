# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`/approve` and `/team` in the console: the same work as `anka approve` and `anka team`."""

from __future__ import annotations

from pathlib import Path
from typing import List

from anka.cli.language import t
from anka.company import approvals, brand, shared
from anka.execution.validation import split_command


def _words(argument: str) -> List[str]:
    try:
        return split_command(argument)
    except ValueError as exc:  # A quote that is never closed.
        raise RuntimeError(str(exc)) from exc


def approve(root: Path, argument: str) -> List[str]:
    """Say yes to a change by its digest, with the key file; the lines say where it was kept.

    Without --yes nothing is signed: the guarded diff is shown, and the same words with --yes sign.
    """
    words = _words(argument)
    yes = "--yes" in words
    words = [word for word in words if word != "--yes"]
    if len(words) != 2:
        raise RuntimeError(t("Write the change digest and the key file: /approve DIGEST KEY_FILE"))
    if not yes:
        try:
            shown = approvals.review(root, words[0].lower())
        except approvals.ApprovalError as exc:
            raise RuntimeError(str(exc)) from exc
        return [*shown.splitlines(), t("To approve, write: /approve DIGEST KEY_FILE --yes")]
    try:
        target = approvals.sign(root, words[0].lower(), Path(words[1]).expanduser())
    except approvals.ApprovalError as exc:
        raise RuntimeError(str(exc)) from exc
    return [t("Approved. Kept in {path}.", path=str(target))]


def build() -> List[str]:
    """Which branded build this is, with its defaults and colours; nothing is changed."""
    return brand.lines()


def team(argument: str) -> List[str]:
    """`use PATH`, `status` or `accept DIGEST` for the team's shared setup."""
    words = _words(argument) or ["status"]
    try:
        if words[0] == "use" and len(words) == 2:
            shared.use(Path(words[1]))
        elif words[0] == "accept" and len(words) == 2:
            shared.accept(words[1])
        elif words == ["status"]:
            pass
        else:
            raise RuntimeError(t("Write: /team use PATH, /team status or /team accept DIGEST"))
        current = shared.status()
    except shared.SharedError as exc:
        raise RuntimeError(str(exc)) from exc
    return share_lines(current)


def share_lines(current: shared.Status) -> List[str]:
    if current.folder is None:
        return [t("No shared setup is named. Use anka team use PATH first.")]
    lines = [t("Shared folder: {path}", path=str(current.folder))]
    if current.in_use:
        lines.append(t("In use: the accepted copy, digest {digest}.", digest=current.accepted))
    else:
        lines.append(t("Not in use until you accept it. Digest: {digest}", digest=current.digest))
    lines += [t("Changed: {name}", name=name) for name in current.changes]
    return lines
