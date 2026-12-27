# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Merge one pull request, and only when the user named it and people approved it.

Every condition is read from GitHub at the moment of the merge: open, not a draft, approved, all
checks green, branch clean, and the head is the commit that was read. The method is one the
repository allows; the user's choice comes first, else the first allowed one. The user is asked
once, after the conditions hold. An unattended run never merges. The merge is never forced and
never uses an admin right; a branch that moved since it was read is refused by GitHub itself
(--match-head-commit).
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from anka.github import GitHubError, _run

FIELDS = (
    "number,title,state,isDraft,reviewDecision,mergeStateStatus,headRefOid,headRefName,"
    "baseRefName,statusCheckRollup"
)
# Checks that count as passed; anything else (pending, failed, cancelled) keeps the merge back.
PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}
# A branch that is behind, conflicting or failing a rule is not merged by Anka. UNSTABLE is out:
# it means a check failed, and a failed check is never merged past.
CLEAN_STATES = {"CLEAN", "HAS_HOOKS"}
METHODS = {"merge": "--merge", "squash": "--squash", "rebase": "--rebase"}
ALLOWED_KEYS = {
    "merge": "mergeCommitAllowed",
    "squash": "squashMergeAllowed",
    "rebase": "rebaseMergeAllowed",
}


class MergeError(RuntimeError):
    """The merge cannot be planned; the text says why."""


@dataclass(frozen=True)
class Plan:
    number: int
    title: str
    head_branch: str
    base_branch: str
    head_sha: str
    method: str
    reasons: List[str] = field(default_factory=list)

    @property
    def question(self) -> str:
        return (
            f'Merge #{self.number} "{self.title}" ({self.head_branch}) into {self.base_branch} '
            f"with a {self.method} commit? Approved and every check passed."
        )


@dataclass(frozen=True)
class Verdict:
    merged: bool
    reason: str


def blocked_by(facts: Dict[str, Any]) -> List[str]:
    """Why a merge is not allowed now; an empty list when every condition holds."""
    reasons: List[str] = []
    if facts.get("state") != "OPEN":
        reasons.append("the pull request is not open")
    if facts.get("isDraft"):
        reasons.append("the pull request is a draft")
    if facts.get("reviewDecision") != "APPROVED":
        reasons.append("people have not approved it")
    checks = facts.get("statusCheckRollup") or []
    if not checks:
        reasons.append("no checks were reported")
    for check in checks:
        # A check has a conclusion once done; a run that is still going has none.
        result = str(check.get("conclusion") or check.get("state") or "").upper()
        if result not in PASSED:
            reasons.append(f"a check did not pass: {check.get('name') or 'unnamed'}")
            break
    if facts.get("mergeStateStatus") not in CLEAN_STATES:
        reasons.append("GitHub does not say the branch is clean")
    return reasons


def _gh(root: Path, *arguments: str, timeout: float = 120.0) -> str:
    if shutil.which("gh") is None:
        raise GitHubError("This needs the GitHub CLI: https://cli.github.com")
    return _run(["gh", *arguments], root, timeout)


def allowed_methods(root: Path) -> List[str]:
    """The merge methods the repository allows, in Anka's order of preference."""
    data = json.loads(_gh(root, "repo", "view", "--json", ",".join(ALLOWED_KEYS.values())))
    return [name for name, key in ALLOWED_KEYS.items() if data.get(key)]


def prepare(root: Path, number: int, method: Optional[str] = None) -> Plan:
    """Read the pull request and the methods, and say what is missing; nothing is merged."""
    if method is not None and method not in METHODS:
        raise MergeError(f"Unknown merge method: {method}; use merge, squash or rebase")
    facts = json.loads(_gh(root, "pr", "view", str(number), "--json", FIELDS))
    allowed = allowed_methods(root)
    reasons = blocked_by(facts)
    chosen = method or (allowed[0] if allowed else "")
    if not chosen or chosen not in allowed:
        reasons.append(f"the repository does not allow a {chosen or 'merge'} commit")
    return Plan(
        number=int(facts["number"]),
        title=str(facts.get("title") or "").strip(),
        head_branch=str(facts.get("headRefName") or ""),
        base_branch=str(facts.get("baseRefName") or ""),
        head_sha=str(facts["headRefOid"]),
        method=chosen,
        reasons=reasons,
    )


def perform(root: Path, plan: Plan) -> Verdict:
    """Merge the planned pull request; the head must still be the commit that was read."""
    if plan.reasons:
        return Verdict(False, "; ".join(plan.reasons))
    _gh(
        root,
        "pr",
        "merge",
        str(plan.number),
        METHODS[plan.method],
        "--match-head-commit",
        plan.head_sha,
        timeout=300.0,
    )
    return Verdict(True, f"merged #{plan.number} with a {plan.method} commit")


def merge(
    root: Path,
    number: int,
    named_by_user: bool,
    ask: Callable[[str], bool],
    method: Optional[str] = None,
    unattended: bool = False,
) -> Verdict:
    """Merge the named pull request once the user says yes; nothing else is merged."""
    if unattended:
        return Verdict(False, "an unattended run never merges")
    if not named_by_user:
        return Verdict(False, "the user did not name this pull request")
    plan = prepare(root, number, method)
    if plan.reasons:
        return Verdict(False, "; ".join(plan.reasons))
    if not ask(plan.question):
        return Verdict(False, "the user said no")
    return perform(root, plan)
