# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Whether a request is easy, by plain signs only: its length, how many files it names, and words.

Used by `/model auto` when the user turned on agents.easy_first and named the models: an easy
request starts on models.easy, and moves to models.stronger after a failed check. No model is asked
to judge; the signs are the same every time, so a test can show them.
"""

from __future__ import annotations

import re

EASY_CHARS = 400  # Longer than this is work for the stronger model.
EASY_WORDS = 25  # A request this short is easy even without a word that says so.
MAX_FILES = 1  # Naming two or more files is not an easy request.

EASY = re.compile(
    r"\b(rename|typo|spelling|comment|docstring|indent\w*|whitespace|log message|"
    r"yazım|imla|yorum|adını değiştir\w*|isim değiştir\w*|yeniden adlandır\w*|boşluk)",
    re.IGNORECASE,
)
HARD = re.compile(
    r"\b(design\w*|why|architect\w*|refactor\w*|explain\w*|plan|security|performance|race|"
    r"concurren\w*|debug\w*|investigat\w*|migrat\w*|tasarla\w*|tasarım\w*|neden|mimari\w*|"
    r"güvenlik\w*|açıkla\w*|performans\w*|eşzamanlı\w*|hata ayıkla\w*|araştır\w*|göç\w*)",
    re.IGNORECASE,
)
FILE = re.compile(r"[\w./-]+\.[A-Za-z]{1,6}\b")


def judge(text: str) -> str:
    """ "easy" or "hard" by the signs of the request."""
    if HARD.search(text):
        return "hard"
    if len(text) > EASY_CHARS or len(set(FILE.findall(text))) > MAX_FILES:
        return "hard"
    if EASY.search(text) or len(text.split()) <= EASY_WORDS:
        return "easy"
    return "hard"
