# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A secret key among typed words: it goes to no model before a yes, and never to the history file."""

import re

from prompt_toolkit.history import FileHistory

KEY = re.compile(
    r"\b(?:(?:sk|pk|rk|ghp|gho|ghs|github_pat|glpat|xox[abprs])[-_][A-Za-z0-9_-]{16,}"
    r"|AIza[A-Za-z0-9_-]{30,}|AKIA[A-Z0-9]{16}\b)"
)


def typed_key(text: str) -> bool:
    return bool(KEY.search(text))


class KeylessHistory(FileHistory):
    """The kept requests, without those that hold a key: those can be recalled until Anka ends."""

    def store_string(self, string: str) -> None:
        if not typed_key(string):
            super().store_string(string)
