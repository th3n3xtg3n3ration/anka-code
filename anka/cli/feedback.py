# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka feedback`: the user's own words with the bug report's facts, written to a file for them.

Nothing is sent. The text is shown in full first and written into the Anka folder; no address of the
maker is known to Anka, so the file is for the user to send by their own means.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Optional

from anka.cli import bug_report
from anka.screen.privacy import clean_text
from anka.workspace import config_root

FOLDER = "feedback"
MESSAGE_MAX = 4_000


def build(message: str, now: Optional[dt.datetime] = None) -> str:
    """The message as the user wrote it, cut and redacted, then the same facts a bug report holds."""
    words = bug_report._tidy(clean_text(message.strip(), MESSAGE_MAX))
    if not words:
        raise ValueError('feedback needs words: anka feedback "what you think"')
    return f"Anka Code feedback\n\n{words}\n\n---\n{bug_report.build(now)}"


def default_path(now: Optional[dt.datetime] = None) -> Path:
    stamp = (now or dt.datetime.now()).strftime("%Y%m%d-%H%M%S")
    return config_root() / FOLDER / f"feedback-{stamp}.txt"
