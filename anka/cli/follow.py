# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`/pr follow [NUMBER]`: look at a pull request from time to time, and repair what it asks for.

Looks cost no model call. Failed checks start the request /ci makes; new review comments of people
with write access start the one /comments makes. A repair is committed and pushed to the head
branch of the pull request, never forced, and only when the folder was clean before the repair
and its tests did not fail. Nothing is merged; a merge or a closing ends the following.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import subprocess
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional, Set, Tuple

from anka.cli import when
from anka.cli.language import t
from anka.execution import autocommit
from anka.execution.validation import ValidationStatus
from anka.github import GitHubError, _run, read_failed_checks
from anka.pull_comments import PullComments, read_pull_comments

MAX_ROUNDS = 5
ENDS = ("MERGED", "CLOSED")
CONFLICTING = "CONFLICTING"
# Reasons the following ends with; English keys, translated where they are shown.
REASON_ROUNDS = "the repair rounds are done"
REASON_BUDGET = "the budget is used up"
REASON_SAME = "the same checks failed again after a repair"
REASON_MERGED = "the pull request is merged"
REASON_CLOSED = "the pull request is closed"
REASON_STOPPED = "stopped by you"
# What GitHub runs with the secrets of the project. A log or a comment may have led the model
# there, so such a repair waits for the user's eyes.
GITHUB_RUNS = (".github/", ".gitlab-ci.yml", ".circleci/", "azure-pipelines")
Run = when.Run
Fire = Callable[[str, float], Awaitable[Any]]  # The request, and what it may cost.
Tell = Callable[[str], None]
LOOK_ERRORS = when.LOOK_ERRORS + (subprocess.SubprocessError,)


def command(argument: str) -> Optional[Tuple[str, str]]:
    """What `/pr follow ...` asks: ("start", number), ("stop", ""), or None for a hint to /pr."""
    words = argument.split()
    if not words or words[0].lower() != "follow":
        return None
    rest = words[1:]
    if not rest:
        return "start", ""
    if rest == ["stop"]:
        return "stop", ""
    if len(rest) == 1 and rest[0].lstrip("#").isdigit():
        return "start", rest[0].lstrip("#")
    return None  # Words after /pr are a hint, as they always were.


@dataclass(frozen=True)
class Pull:
    number: str
    state: str
    head: str
    cross: bool
    mergeable: str
    # The comments of others and the reviews, by id: a change of these is news.
    ids: str


def read_pull(root: Path, number: str, run: Run = _run) -> Pull:
    """The pull request with this number, or the one of the checked out branch if none is named."""
    fields = "number,state,headRefName,isCrossRepository,mergeable,comments,reviews"
    argv = ["gh", "pr", "view", *([number] if number else []), "--json", fields]
    data = json.loads(run(argv, root))
    comments = [item for item in data.get("comments", []) if not item.get("viewerDidAuthor")]
    ids = ",".join(sorted(str(item.get("id")) for item in comments + data.get("reviews", [])))
    return Pull(
        str(data["number"]),
        str(data["state"]),
        str(data["headRefName"]),
        bool(data["isCrossRepository"]),
        str(data.get("mergeable") or ""),
        ids,
    )


@dataclass
class Snap:
    pull: Pull
    branch: str  # The branch checked out in this folder.
    checks: when.Look  # What the checks of this commit say, as /when reads them.


def look(root: Path, number: str, run: Run = _run) -> Snap:
    pull = read_pull(root, number, run)
    return Snap(pull, run(["git", "branch", "--show-current"], root), when.checks_look(root, run))


def fingerprint(item: Any) -> str:
    """What a review item says, so that the same comment is not answered twice."""
    said = "\n".join(f"{comment.author}\n{comment.text}" for comment in item.comments)
    return hashlib.sha256(said.encode("utf-8")).hexdigest()


@dataclass
class Follow:
    number: str
    branch: str
    budget: float
    clock: Callable[[], float] = time.monotonic
    active: bool = True
    reason: str = ""
    rounds: int = 0
    spent: float = 0.0
    started: float = 0.0
    # Fingerprints of the comments that were there before, or handed to a repair.
    answered: Set[str] = field(default_factory=set)
    # The failed checks the last repair was for; the same ones again mean it did not work.
    repaired: str = ""
    # The comment ids read last; None before the first read, which is the baseline.
    ids: Optional[str] = None
    pending: Optional[PullComments] = None
    # Notes that were said and are not said again until they stop being true.
    said: Set[str] = field(default_factory=set)
    interval: float = when.BASE_SECONDS

    def __post_init__(self) -> None:
        self.started = self.clock()

    def stop(self, reason: str) -> None:
        if self.active:
            self.active, self.reason = False, reason

    def expired(self) -> bool:
        return self.clock() - self.started >= when.LIFETIME_SECONDS


def _once(follow: Follow, key: str, tell: Tell, text: str) -> None:
    if key not in follow.said:
        follow.said.add(key)
        tell(text)


async def drive(
    follow: Follow,
    root: Path,
    busy: Callable[[], bool],
    fire: Fire,
    tell: Tell,
    run: Run = _run,
    sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
    poll: float = 1.0,
) -> None:
    """Look on the interval; repair when there is work and the folder is clean."""
    while True:
        if follow.expired():
            follow.stop(when.END_OF_LIFE)
            break
        try:
            acted = await tick(follow, root, busy, fire, tell, run, sleep, poll)
            follow.said.discard("look")
        except LOOK_ERRORS as exc:
            acted = False  # The next look tries again.
            why = (str(exc).strip() or type(exc).__name__).splitlines()[0]
            _once(
                follow,
                "look",
                tell,
                t("Could not look at it now; Anka keeps trying: {why}", why=why),
            )
        if not follow.active:
            break
        follow.interval = (
            when.BASE_SECONDS if acted else min(when.MAX_SECONDS, follow.interval * when.GROWTH)
        )
        await sleep(follow.interval)
        if not follow.active:
            break


async def tick(
    follow: Follow,
    root: Path,
    busy: Callable[[], bool],
    fire: Fire,
    tell: Tell,
    run: Run,
    sleep: Callable[[float], Awaitable[object]],
    poll: float,
) -> bool:
    """One look and what it leads to; True when something was said or done."""
    snap = await asyncio.to_thread(look, root, follow.number, run)
    pull = snap.pull
    if pull.state in ENDS:
        tell(t("Pull request {number} is {state}.", number=pull.number, state=pull.state.lower()))
        follow.stop(REASON_MERGED if pull.state == "MERGED" else REASON_CLOSED)
        return True
    if pull.mergeable == CONFLICTING:
        _once(
            follow,
            "conflict",
            tell,
            t(
                "Pull request {number} conflicts with its base branch. Resolve that yourself.",
                number=pull.number,
            ),
        )
    else:
        follow.said.discard("conflict")
    if pull.cross or snap.branch != pull.head:
        _once(
            follow,
            "branch",
            tell,
            t(
                "Anka repairs pull request {number} only on its own branch {branch}, checked "
                "out here. Nothing is changed until then.",
                number=pull.number,
                branch=pull.head,
            ),
        )
        return False
    follow.said.discard("branch")
    if pull.ids != follow.ids:
        try:
            found = await asyncio.to_thread(read_pull_comments, root, int(pull.number), False)
        except LOOK_ERRORS:  # The checks can still be repaired; the comments are read again.
            _once(
                follow,
                "comments",
                tell,
                t("Could not read the review comments now; Anka keeps trying."),
            )
        else:
            follow.said.discard("comments")
            if follow.ids is None:  # What was there when the following began is not new.
                follow.answered |= {fingerprint(item) for item in found.items}
            else:
                fresh = [item for item in found.items if fingerprint(item) not in follow.answered]
                follow.pending = replace(found, items=fresh) if fresh else None
            follow.ids = pull.ids
    failing = snap.checks[0].startswith("failed:")
    if snap.checks[0] == "passed":
        follow.repaired = ""  # The repair worked; the same check may break again later.
    if failing and follow.repaired == snap.checks[0]:
        follow.stop(REASON_SAME)
        return True
    if failing:
        kind = "checks"
    elif follow.pending is not None:
        kind = "comments"
    else:
        return False
    if follow.rounds >= MAX_ROUNDS:
        follow.stop(REASON_ROUNDS)
        return True
    if follow.spent >= follow.budget:
        follow.stop(REASON_BUDGET)
        return True
    # First the user's own work ends: it may commit, change files or take another branch.
    while busy() and follow.active:
        await sleep(poll)
    if not follow.active:
        return True
    dirty = await asyncio.to_thread(autocommit.start, root)
    if dirty.refused or dirty.dirty is None or dirty.dirty:
        _once(
            follow, "dirty", tell, t("Uncommitted changes are here. Anka waits for a clean folder.")
        )
        return False
    follow.said.discard("dirty")
    remote = await asyncio.to_thread(_remote, root, follow.branch)
    before = await asyncio.to_thread(_remote_sha, root, remote, follow.branch) if remote else ""
    if not before:
        _once(
            follow,
            "remote",
            tell,
            t("The branch has no remote branch to push to; nothing is pushed."),
        )
        return False
    follow.said.discard("remote")
    if await asyncio.to_thread(_here, root) != (follow.branch, before):
        _once(
            follow,
            "ahead",
            tell,
            t("This branch has commits not on GitHub yet; Anka waits until they are pushed."),
        )
        return False
    follow.said.discard("ahead")
    if kind == "checks":
        try:
            checks = await asyncio.to_thread(read_failed_checks, root)
        except GitHubError as exc:
            _once(follow, "log", tell, str(exc))
            return False
        follow.said.discard("log")
        request, prints = checks.request, set()
        what = t("failed checks: {names}", names=", ".join(checks.names))
        label = f"fix failed checks {', '.join(checks.names)}"
    else:
        assert follow.pending is not None
        request = follow.pending.request
        prints = {fingerprint(item) for item in follow.pending.items}
        what = t("new review comments")
        label = "answer review comments"
    if busy() or not follow.active:
        return True  # The user was faster; the next look comes soon.
    follow.rounds += 1
    follow.answered |= prints
    if kind == "checks":
        follow.repaired = snap.checks[0]
    else:
        follow.pending = None
    tell(t("Repair {number} of {max}: {what}", number=follow.rounds, max=MAX_ROUNDS, what=what))
    report = await fire(request, follow.budget - follow.spent)
    if report is not None:
        follow.spent += report.usage.cost_usd
    await finish(follow, root, report, label, before, remote, tell)
    return True


async def finish(
    follow: Follow,
    root: Path,
    report: Any,
    label: str,
    before: str,
    remote: str,
    tell: Tell,
) -> None:
    """Commit what the repair changed and push it to the head branch; nothing is forced."""
    if report is None or report.status != "done":
        tell(t("The repair did not finish; nothing is pushed."))
        return
    validation = report.validation
    if validation is not None and validation.status is ValidationStatus.FAILED:
        tell(t("The tests failed after the repair; nothing is pushed."))
        return
    if not report.changed:
        tell(t("The repair changed no file; nothing is pushed."))
        return
    try:
        # The console may have committed the repair already (git.auto_commit).
        left = await asyncio.to_thread(
            _run, ["git", "status", "--porcelain", "--", *report.changed], root
        )
        if left:
            await asyncio.to_thread(
                autocommit.commit_turn, root, report.changed, set(), report.mixed, label
            )
        branch, here = await asyncio.to_thread(_here, root)
        count = await asyncio.to_thread(
            _run, ["git", "rev-list", "--count", f"{before}..{here}"], root
        )
    except (
        autocommit.Refused,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
        GitHubError,
    ) as exc:
        tell(t("Not committed: {why}", why=str(exc) or "git"))
        return
    if here == before:
        tell(t("The repair changed no file that Git keeps; nothing is pushed."))
        return
    if branch != follow.branch or count != "1" or report.mixed:
        # Someone else worked here meanwhile: what is theirs is not Anka's to push.
        tell(
            t("Committed here, not pushed: other changes came in between. Look and push yourself.")
        )
        return
    runs = [path for path in report.changed if path.startswith(GITHUB_RUNS)]
    if runs:
        tell(
            t(
                "Committed here, not pushed: {files} decides what GitHub runs. Look and push yourself.",
                files=", ".join(runs),
            )
        )
        return
    try:
        now = await asyncio.to_thread(_remote_sha, root, remote, follow.branch)
        if now != before:
            tell(
                t(
                    "Committed here, not pushed: the branch {branch} on GitHub has moved.",
                    branch=follow.branch,
                )
            )
            return
        await asyncio.to_thread(
            _run, ["git", "push", remote, f"{here}:refs/heads/{follow.branch}"], root
        )
    except GitHubError as exc:
        tell(t("Committed here, not pushed: {why}", why=str(exc)))
        return
    tell(t("Pushed to {branch}: {files}", branch=follow.branch, files=", ".join(report.changed)))


def _here(root: Path) -> Tuple[str, str]:
    """The branch checked out now, and its commit."""
    return (
        _run(["git", "branch", "--show-current"], root),
        _run(["git", "rev-parse", "HEAD"], root),
    )


def _remote(root: Path, branch: str) -> str:
    try:
        return _run(["git", "config", f"branch.{branch}.remote"], root)
    except GitHubError:
        return ""


def _remote_sha(root: Path, remote: str, branch: str) -> str:
    listing = _run(["git", "ls-remote", "--heads", remote, f"refs/heads/{branch}"], root)
    return listing.split()[0] if listing else ""
