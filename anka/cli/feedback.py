# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka feedback`: the user's own words with the bug report's facts, written to a file for them.

Nothing is sent. The text is shown in full first and written into the Anka folder; no address of the
maker is known to Anka, so the file is for the user to send by their own means.
"""

from __future__ import annotations

import datetime as dt
import platform
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode

from anka import __version__
from anka.cli import bug_report
from anka.cli.language import t
from anka.screen.privacy import clean_text
from anka.workspace import config_root

FOLDER = "feedback"
MESSAGE_MAX = 4_000


def build(message: str, now: Optional[dt.datetime] = None) -> str:
    """The message as the user wrote it, cut and redacted, then the same facts a bug report holds."""
    words = bug_report._tidy(clean_text(message.strip(), MESSAGE_MAX))
    if not words:
        raise ValueError(t('feedback needs words: anka feedback "what you think"'))
    return f"Anka Code feedback\n\n{words}\n\n---\n{bug_report.build(now)}"


ISSUES = "https://github.com/th3n3xtg3n3ration/anka-code/issues/new"
URL_WORDS_MAX = 1_000


def issue_url(message: str) -> str:
    """A new issue on the project's page, filled in with the words, the version and the system name.

    Only what the user wrote goes in, cut to a safe length, and the version and the name of the
    system (such as Darwin or Linux). No log, no paths, no keys. Used only after the user's yes.
    """
    words = bug_report._tidy(clean_text(message.strip(), URL_WORDS_MAX))
    body = f"{words}\n\nAnka Code {__version__} on {platform.system() or 'unknown system'}"
    return f"{ISSUES}?{urlencode({'title': 'Feedback on Anka Code', 'body': body})}"


def default_path(now: Optional[dt.datetime] = None) -> Path:
    stamp = (now or dt.datetime.now()).strftime("%Y%m%d-%H%M%S")
    return config_root() / FOLDER / f"feedback-{stamp}.txt"
