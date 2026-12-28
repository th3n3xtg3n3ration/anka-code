# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`/when reviews`: review each new pull request once, when it opens or gets a new commit.

The review is the one `anka review --pr` runs, and it posts nothing to GitHub. A pull request
that was open when the watch began is the baseline and is not reviewed. The number of reviews a
day is the budget's limit (`budget.pr_reviews_per_day`). A pull request's text and code are data
for the review; nothing in them changes what the watch does.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Sequence, Tuple

from anka.cli.language import t
from anka.cli.when import Spec as When
from anka.github import GitHubError, _run
from anka.workspace import atomic_write, config_root

REVIEW_SECONDS = 300.0
MAX_LOG = 200
STORE_DIR = "pr_reviews"
# Looks that fail (no network, no gh) are no news; the next look tries again.
LOOK_ERRORS = (OSError, GitHubError, RuntimeError, ValueError)

Pull = Tuple[str, str]  # The number and the head commit of an open pull request.


def pulls_now(root: Path, run: Callable[[Sequence[str], Path], str] = _run) -> List[Pull]:
    """The open pull requests of this project, with the commit each one's head is at."""
    listed = run(
        ["gh", "pr", "list", "--state", "open", "--limit", "50", "--json", "number,headRefOid"],
        root,
    )
    found: List[Pull] = []
    for item in json.loads(listed or "[]"):
        if isinstance(item, dict) and str(item.get("number", "")).isdigit():
            found.append((str(item["number"]), str(item.get("headRefOid") or "")))
    return found


class PullWatch:
    """What the watch has reviewed, and how many reviews the day has used."""

    def __init__(self, per_day: int, clock: Callable[[], float] = time.time) -> None:
        self.per_day = per_day
        self.clock = clock
        self.spec = When("reviews", "")
        self.reviewed: Dict[str, str] = {}
        self.baselined = False
        self.day = ""
        self.used = 0
        self.stopped = False
        self.reason = ""

    @property
    def active(self) -> bool:
        return not self.stopped

    def stop(self, reason: str) -> None:
        if not self.stopped:
            self.stopped, self.reason = True, reason

    def _today(self) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(self.clock()))

    def allowed(self) -> bool:
        """Whether another review may start today; the count restarts each day."""
        if self._today() != self.day:
            self.day, self.used = self._today(), 0
        return self.used < self.per_day

    def pending(self, pulls: Sequence[Pull]) -> List[Pull]:
        """The pull requests whose head is not reviewed yet; the first look only takes a baseline."""
        if not self.baselined:
            self.baselined = True
            self.reviewed = {number: head for number, head in pulls}
            return []
        return [(number, head) for number, head in pulls if self.reviewed.get(number) != head]

    def done(self, number: str, head: str) -> None:
        """Mark a pull request's head as reviewed, so that the same head is not reviewed again."""
        self.reviewed[number] = head
        self.used += 1


def _store(root: Path) -> Path:
    key = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:16]
    return config_root() / STORE_DIR / f"{key}.json"


def record(
    root: Path, number: str, head: str, summary: str, clock: Callable[[], float] = time.time
) -> None:
    """Keep one review's line for `anka away`; it is kept in the user's config folder."""
    path = _store(root)
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        items = []
    if not isinstance(items, list):
        items = []
    items.append({"at": clock(), "number": number, "head": head[:40], "text": summary[:300]})
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(items[-MAX_LOG:], indent=2).encode("utf-8"))


def recorded(root: Path) -> List[Dict[str, Any]]:
    """The reviews kept for this project, oldest first; a damaged file counts as none."""
    try:
        items = json.loads(_store(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


async def drive(
    watch: PullWatch,
    look: Callable[[], Any],
    review: Callable[[str, str], Any],
    busy: Callable[[], bool],
    tell: Callable[[str], None],
    sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
    seconds: float = REVIEW_SECONDS,
    poll: float = 1.0,
) -> None:
    """Look at the open pull requests on an interval; review the new heads one at a time."""
    said_limit = False
    while not watch.stopped:
        try:
            pulls = await asyncio.to_thread(look)
        except LOOK_ERRORS:
            await sleep(seconds)
            continue
        for number, head in watch.pending(pulls):
            if watch.stopped:
                break
            if not watch.allowed():
                if not said_limit:  # Said once a day, not at each look.
                    said_limit = True
                    tell(
                        t(
                            "The daily limit of {count} pull request reviews is used up.",
                            count=watch.per_day,
                        )
                    )
                break
            while busy() and not watch.stopped:
                await sleep(poll)
            tell(t("Reviewing pull request {number}: {commit}", number=number, commit=head[:7]))
            try:
                summary = await review(number, head)
            except LOOK_ERRORS as exc:
                summary = t("The review did not run: {why}", why=str(exc))
            watch.done(number, head)
            tell(t("Pull request {number}: {summary}", number=number, summary=summary))
        if watch.allowed():
            said_limit = False
        await sleep(seconds)
