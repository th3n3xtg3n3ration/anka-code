# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The next step after an answer: a short label on the grey line that sums up the turn.

Tab in the empty box takes the full request. Rules only, no model call: a step is offered where
the turn's facts make it plain (files changed, no tests run after them). An answer that ends
with a question offers nothing; the user's own words come next.
"""

from __future__ import annotations

from typing import Optional, Tuple

from anka.cli.language import t


def pick(changed: bool, tested: bool, answer: str, auto_commit: bool) -> Optional[Tuple[str, str]]:
    """(label on the line, request Tab puts in the box), or None when no step is plain."""
    if not changed or answer.rstrip().endswith("?"):
        return None
    if not tested:
        return (t("run the tests"), t("Run the tests of these changes and fix what fails."))
    if not auto_commit:
        return (t("write the commit message"), t("Write a commit message for these changes."))
    return None
