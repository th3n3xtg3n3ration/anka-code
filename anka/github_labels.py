# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The GitHub workflow that starts Anka by a label: "anka" on an issue solves it, "anka-review" on
a pull request reviews it. Anka writes the file only after a yes; GitHub runs it once it is committed.

Only people with write access may add labels, and the workflow checks that again before it runs
Anka. An issue's text is the task, as `anka issue` takes it; the workflow never runs a command the
text names.
"""

from __future__ import annotations

import re
from pathlib import Path

from anka import __version__
from anka.cli.language import t

PATH = Path(".github") / "workflows" / "anka.yml"
# The action of this very release, so that the workflow does what this Anka knows.
ACTION = f"th3n3xtg3n3ration/anka-code@v{__version__}"
VERSION = re.compile(r"(?<=anka-code@v)[\d.]+")
ISSUE_LABEL = "anka"
REVIEW_LABEL = "anka-review"
# The keys the action looks for, from the repository's secrets; an empty one is not a key.
KEYS = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "GEMINI_API_KEY",
    "DEEPSEEK_API_KEY",
)

_TEMPLATE = """# Written by Anka Code. Adding the label "anka" to an issue starts work on it; adding
# "anka-review" to a pull request reviews it. Only people with write access can add labels.
name: Anka Code
on:
  issues:
    types: [labeled]
  pull_request:
    types: [labeled]
permissions:
  contents: read
concurrency:
  group: anka-${{ github.event.issue.number || github.event.pull_request.number }}
  cancel-in-progress: false
jobs:
  solve:
    if: github.event_name == 'issues' && github.event.label.name == 'anka'
    runs-on: ubuntu-latest
    timeout-minutes: 60
    permissions:
      contents: write
      issues: write
      pull-requests: write
    steps:
      - uses: actions/checkout@v7
      - name: Check that the person may label
        env:
          GH_TOKEN: ${{ github.token }}
          SENDER: ${{ github.event.sender.login }}
        run: |
          permission=$(gh api "repos/$GITHUB_REPOSITORY/collaborators/$SENDER/permission" --jq .permission)
          case "$permission" in
            admin|maintain|write) ;;
            *) echo "::error::$SENDER may not add labels here"; exit 1 ;;
          esac
      - uses: __ACTION__
        with:
          issue: ${{ github.event.issue.number }}
          model: ${{ vars.ANKA_MODEL || 'openrouter/free' }}
          budget: "2"
        env:
__KEYS__
  review:
    if: github.event_name == 'pull_request' && github.event.label.name == 'anka-review' && github.event.pull_request.head.repo.full_name == github.repository
    runs-on: ubuntu-latest
    timeout-minutes: 30
    permissions:
      contents: read
      pull-requests: write
    steps:
      - uses: actions/checkout@v7
      - name: Check that the person may label
        env:
          GH_TOKEN: ${{ github.token }}
          SENDER: ${{ github.event.sender.login }}
        run: |
          permission=$(gh api "repos/$GITHUB_REPOSITORY/collaborators/$SENDER/permission" --jq .permission)
          case "$permission" in
            admin|maintain|write) ;;
            *) echo "::error::$SENDER may not add labels here"; exit 1 ;;
          esac
      - uses: __ACTION__
        with:
          pull-request: ${{ github.event.pull_request.number }}
          model: ${{ vars.ANKA_MODEL || 'openrouter/free' }}
          budget: "2"
        env:
__KEYS__
"""


def workflow_text() -> str:
    """The workflow file, with the released action."""
    action = ACTION
    keys = "\n".join(f"          {key}: ${{{{ secrets.{key} }}}}" for key in KEYS)
    return _TEMPLATE.replace("__ACTION__", action).replace("__KEYS__", keys)


def path_of(root: Path) -> Path:
    return root / PATH


def state(root: Path) -> str:
    """ "none" without the file, "same" or "older" when it is the one Anka writes, else "other"."""
    target = path_of(root)
    if not target.exists():
        return "none"
    try:
        there = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return "other"
    if there == workflow_text():
        return "same"
    # Written by an earlier Anka and not touched since: only the version differs.
    return "older" if VERSION.sub("", there) == VERSION.sub("", workflow_text()) else "other"


def write(root: Path) -> Path:
    """Write the workflow file; a different file there is kept, and a ValueError says so."""
    current = state(root)
    if current == "other":
        raise ValueError(
            t("{path} is there and is not Anka's; move it away first, then ask again", path=PATH)
        )
    target = path_of(root)
    if current != "same":
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(workflow_text(), encoding="utf-8")
    return target
