# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The console action that a request means, from its plain words and without a model.

The tool names the usual actions. For any other, the model says what the user wants in plain
words, and these rules look for the action among the words of its name, its command, its
description and the examples of the route, in English and Turkish. What they cannot settle
goes to the route's question, as before.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Dict, FrozenSet, List, Optional, Tuple

from anka.cli import actions

# Words that say nothing about which action is meant, in English and Turkish.
STOP = frozenset(
    "a an the to of my me i it is this that in on for and or with be do please can you at from "
    "by as so if then what how who which when where why bu şu o ve bir ne için mi mı mu mü ile "
    "da de ki ya ben sen bana beni bize bunu şunu olan olarak gibi daha çok".split()
)
WORD = re.compile(r"[^\W\d_]+")
# Fewer words in common than this, and the rules do not decide alone.
CLEAR = 2
# Two or three actions that tie are named to the model; more than that is no help.
FEW = (2, 3)


def stems(text: str) -> FrozenSet[str]:
    """The words of a text as stems: plural s dropped, and the first five letters, so that
    Turkish suffixes such as uygulamasını still match uygulama."""
    found = set()
    for word in WORD.findall(text.lower()):
        if word in STOP or len(word) < 2:
            continue
        if len(word) > 3 and word.endswith("s"):
            word = word[:-1]
        found.add(word[:5])
    return frozenset(found)


@lru_cache(maxsize=1)
def index() -> Dict[str, FrozenSet[str]]:
    """The stems that name each action. Read on first use: the route imports the agent, which
    imports the tools, which import this module."""
    from anka.cli import route

    words: Dict[str, set] = {}
    for name, action in actions.ACTIONS.items():
        words[name] = set(stems(name.replace("_", " ")))
        words[name] |= stems(action.command) | stems(action.when)
    for line in route.PROMPT.splitlines():
        phrase, arrow, target = line.rpartition(" -> ")
        if arrow:  # An example: "undo that -> undo"; "none" names no action.
            name = target.split()[0] if target.split() else ""
            if name in words:
                words[name] |= stems(phrase)
            continue
        name, dash, meaning = line.partition(" - ")
        if dash and name in words:
            words[name] |= stems(meaning.partition("; add ")[0])
    return {name: frozenset(found) for name, found in words.items()}


def ranked(text: str) -> List[Tuple[str, int]]:
    """Each action that shares a word with the text, the most shared first."""
    wanted = stems(text)
    scores = [(name, len(wanted & found)) for name, found in index().items()]
    return sorted((item for item in scores if item[1] > 0), key=lambda item: -item[1])


def clear(text: str) -> Optional[str]:
    """The one action the words clearly name, or None when the rules do not decide."""
    found = ranked(text)
    if not found or found[0][1] < CLEAR:
        return None
    if len(found) > 1 and found[1][1] == found[0][1]:
        return None
    return found[0][0]


def candidates(text: str) -> List[str]:
    """The few actions that tie for the words, to be named to the model."""
    found = ranked(text)
    if not found:
        return []
    top = found[0][1]
    names = [name for name, score in found if score == top]
    if len(names) > FEW[1]:  # The variants of a command make a tie long: the commands stay.
        names = [name for name in names if not actions.ACTIONS[name].small_only]
    return names if FEW[0] <= len(names) <= FEW[1] else []


def built(name: str, text: str) -> Optional[Tuple[str, str]]:
    """The action with the argument the console would take from these words, as for a model's
    own choice; None when it needs more words than these, such as an interval."""
    from anka.cli import route

    return route.build((name, ""), text)
