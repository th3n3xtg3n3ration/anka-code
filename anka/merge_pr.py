# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Merge one pull request, and only when the user named it and people approved it.

Every condition is read from GitHub at the moment of the merge: open, not a draft, approved, all
checks green, and the head is the commit that was read. The user is asked once, after the
conditions hold. The merge is never forced and never uses an admin right; a branch that moved
in the meantime is refused by GitHub itself (--match-head-commit).
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List

from anka.github import GitHubError, _run

FIELDS = "number,state,isDraft,reviewDecision,mergeStateStatus,headRefOid,statusCheckRollup"
# Checks that count as passed; anything else (pending, failed, cancelled) keeps the merge back.
PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}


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
    if facts.get("mergeStateStatus") not in {"CLEAN", "HAS_HOOKS", "UNSTABLE"}:
        reasons.append("GitHub does not say the branch can be merged")
    return reasons


def _facts(root: Path, number: int) -> Dict[str, Any]:
    if shutil.which("gh") is None:
        raise GitHubError("This needs the GitHub CLI: https://cli.github.com")
    return json.loads(_run(["gh", "pr", "view", str(number), "--json", FIELDS], root))


def merge(
    root: Path,
    number: int,
    named_by_user: bool,
    ask: Callable[[str], bool],
) -> Verdict:
    """Merge the named pull request once the user says yes; nothing else is merged."""
    if not named_by_user:
        return Verdict(False, "the user did not name this pull request")
    facts = _facts(root, number)
    reasons = blocked_by(facts)
    if reasons:
        return Verdict(False, "; ".join(reasons))
    # Asked once, with the facts shown; a no ends it, and nothing is retried.
    if not ask(f"Merge pull request #{number} into its base? Approved, checks passed."):
        return Verdict(False, "the user said no")
    head = str(facts["headRefOid"])
    _run(
        ["gh", "pr", "merge", str(number), "--merge", "--match-head-commit", head],
        root,
        timeout=300.0,
    )
    return Verdict(True, f"merged #{number}")
