# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What a message typed while Anka works means: a stop, a question, or words for the request.

Rules, not a model: a small model does not stop or answer when it is asked to, so the platform
decides. A message is a stop only when the whole message is one stop word. A question is a
message that asks about the work or the conversation and does not ask for anything to be done.
When in doubt, a message is an order, and it goes into the request as it always did.
"""

import re
from typing import Optional

# Whole messages only; trailing punctuation does not count, nor case.
STOP_WORDS = frozenset(
    {
        "stop",
        "enough",
        "that's enough",
        "thats enough",
        "that is enough",
        "enough for now",
        "cancel that",
        "dur",
        "dur artık",
        "dur artik",
        "yeter",
        "yeter şimdilik",
        "yeter simdilik",
        "tamam yeter",
        "bırak",
        "birak",
    }
)
TRAILING = re.compile(r"[\s.!?…,;:]+\Z")
ONE_LINE_WORDS = 30

# Things asked to be done: these are orders even with a question mark.
ORDER = re.compile(
    r"\A(?:please|can you|could you|would you|will you|can we|could we|shall we|let'?s|"
    r"add|remove|delete|change|make|fix|write|create|update|use|run|test|show|go|continue|"
    r"keep|leave|rename|move|do|lütfen|ekle|yap|değiştir|kaldır|sil|düzelt|yaz|çalıştır|devam|"
    r"ayrıca|bir de)\b"
    r"|\b(?:also|too|as well|please|lütfen|ayrıca)\b"
    # "Will you do it?" in Turkish: the verb in the aorist, then the question particle.
    r"|\w+(?:ar|er|ır|ir|ur|ür|abilir|ebilir)\s+m[ıiuü]s[ıiuü]n\b",
    re.IGNORECASE,
)
HOW_ABOUT = re.compile(r"\A(?:how about|what if we)\b", re.IGNORECASE)
# Something to do in a later part of the sentence: "when it is done, run the tests", and in
# Turkish at its end, where the verb stands: "neden düşüyorsa onu düzelt".
ORDER_LATER = re.compile(
    r"(?:[,;]|\b(?:and|then|so)\b)\s*(?:then |just )?(?:add|remove|delete|change|make|fix|write|"
    r"create|update|use|run|test|continue|keep|leave|rename|move|do|stop|tell|ask|try)\b"
    r"|\b(?:ekle|yap|değiştir|kaldır|sil|düzelt|yaz|çalıştır|kullan|bırak|koy|taşı|et|dene|oku|bak|"
    r"olsun|kalsın|devam|yapma|silme|ekleme|yazma|dokunma|değiştirme|kullanma)(?:sana|sene)?"
    r"[\s.!]*\Z",
    re.IGNORECASE,
)
# A question in English by its word order alone; "what you did is wrong" is none.
QUESTION_START = re.compile(
    r"\A(?:why\b|how come\b"
    r"|(?:what|how|where|when|which|who|whom|whose)(?:'s| (?:(?!(?:you|we|i|they|it|he|she|this|that|the)\b)\w+ )?(?:is|are|was|were|does|do|did|"
    r"has|have|should|would|could|can|will|many|much))\b"
    r"|(?:is|are|was|were|does|did|has|have|should|would|could|can|will|isn't|aren't|didn't|"
    r"doesn't) (?:it|this|that|these|those|there|the|you|we|i|they|he|she)\b)",
    re.IGNORECASE,
)
# Question words and the Turkish question particle as words of their own, anywhere.
QUESTION_WORD = re.compile(
    r"\b(?:neden|niye|niçin|nasıl|neyi|neye|nerede|nerden|kim|hangi|kaç|nedir|ne zaman|"
    r"ne|mi|mı|mu|mü|mısın|misin|musun|müsün|mıyım|miyim|muyum|müyüz|mısınız|misiniz|"
    r"mıdır|midir|mudur|müdür|değil mi|değil mı)\b",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    return " ".join(text.replace("\u2019", "'").split())


def is_stop(text: str) -> bool:
    """Whether the whole message is a stop word, as Esc would stop the work."""
    if "\n" in text.strip():
        return False
    word = TRAILING.sub("", _clean(text).lower())
    return word in STOP_WORDS


def is_question(text: str) -> bool:
    """Whether the message asks about the work or the conversation, and asks for nothing more."""
    if "\n" in text.strip():
        return False  # A pasted text, or several lines: never a question.
    line = _clean(text)
    if not line or len(line.split()) > ONE_LINE_WORDS or line[0] in "/!":
        return False
    if "`" in line or "<" in line:  # Code, markup: not a question to answer.
        return False
    if ORDER.search(line) or ORDER_LATER.search(line) or HOW_ABOUT.search(line):
        return False
    return line.endswith("?") or bool(QUESTION_START.match(line) or QUESTION_WORD.search(line))


def kind(text: str) -> Optional[str]:
    """ "stop", "question", or None for words that go into the request."""
    if is_stop(text):
        return "stop"
    return "question" if is_question(text) else None
