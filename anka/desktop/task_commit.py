# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Commit what a finished task changed, on the user's yes: only the task's own files, with the
user's own git identity. Nothing is pushed, and no tool's name is written into the message.

What the user is shown is what is committed: the commit takes the files, the message and a digest
of their contents as shown, and refuses when any of them changed since. The git work is shared
with the console's /commit (anka/commit_core.py)."""

from pathlib import Path
from typing import Any, Dict, Optional

from anka import commit_core
from anka.cli.language import t
from anka.kernel.store import SUCCEEDED, TaskStore


def proposal(store: TaskStore, task_id: str) -> Dict[str, Any]:
    """The files the task changed, the message its commit would have, and a digest of the files'
    contents now; nothing is written. Files with changes the task may not have made are named."""
    record = store.get(task_id)
    if record.status != SUCCEEDED:
        raise ValueError(t("Only a task that succeeded can be committed"))
    files = commit_core.checked_names(record.result.get("files") or [])
    if not files:
        raise ValueError(t("The task changed no files"))
    _refuse_if_company_says_no()
    root = Path(record.workspace)
    if not commit_core.has_changes(root, files):
        raise ValueError(t("Those files have no changes to commit"))
    message = _message(record.description, task_id)
    return {
        "task": task_id,
        "files": files,
        "message": message,
        "digest": commit_core.digest(root, files, message),
        "mixed": commit_core.mixed(root, files),
    }


def commit(
    store: TaskStore, task_id: str, confirmed: bool, shown: Optional[Dict[str, Any]] = None
) -> str:
    """Commit the task's files after the user's yes; returns the short hash of the commit.

    ``shown`` is the proposal the user saw. If the files, the message or their contents differ
    now, nothing is committed and the user looks again."""
    if confirmed is not True:
        raise ValueError(t("Nothing was committed: the commit needs your yes"))
    if not shown:
        raise ValueError(t("Nothing was committed: the commit needs your yes"))
    now = proposal(store, task_id)
    if (now["files"], now["message"], now["digest"]) != (
        shown.get("files"),
        shown.get("message"),
        shown.get("digest"),
    ):
        raise ValueError(t("What the task changed is not what you were shown: look at it again"))
    # The person said yes to a commit, so the checks they keep in its hooks run, as in /commit.
    return commit_core.commit(
        Path(store.get(task_id).workspace), now["files"], now["message"], hooks=True
    )


def uncommit(store: TaskStore, task_id: str, short_hash: str) -> None:
    """Take back the task's commit while it is still the newest one: the commit goes, the task's
    changes stay in the files, unstaged. Refused once anything was committed after it, or when the
    newest commit is not this task's."""
    record = store.get(task_id)
    root = Path(record.workspace)
    head = commit_core.git(root, "rev-parse", "--short", "HEAD").strip()
    if not short_hash or head != short_hash.strip():
        raise ValueError(t("That commit is no longer the newest one, so it can't be taken back here"))
    subject = commit_core.git(root, "log", "-1", "--format=%s").strip()
    if subject != _message(record.description, task_id):
        raise ValueError(t("That commit is no longer the newest one, so it can't be taken back here"))
    commit_core.git(root, "reset", "--mixed", "HEAD~1")


def _refuse_if_company_says_no() -> None:
    from anka.company import rules as company_rules

    refused = company_rules.denied_here("commit")
    if refused:
        raise ValueError(refused)


def _message(description: str, task_id: str) -> str:
    first = (description.strip().splitlines() or [""])[0].strip()
    limit = commit_core.MESSAGE_CHARS
    if len(first) > limit:  # Cut between words, never in the middle of one.
        first = first[: limit + 1].rsplit(" ", 1)[0][:limit]
    return first or f"Task {task_id}"
