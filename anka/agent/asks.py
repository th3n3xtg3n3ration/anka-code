# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Steps that wait for the user's yes: a "[ask]" mark on a step of STAGES.md or of a spec's tasks,
or a sentence such as "ask me before step 3" or "3. adımdan önce bana sor".

A step that waits is asked in the console. Where nobody can be asked, it is parked: the work before it is
kept, and the next sentence "yes, go on" starts it. The state is one file per project, in the Anka folder.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from anka.workspace import atomic_write, config_root

ASK_MARK = re.compile(r"\s*\[ask\]\s*$", re.IGNORECASE)
# Short requests only: a sentence inside a long request is part of the request, not a mark.
MAX_SENTENCE = 200
BEFORE_EN = re.compile(
    r"\bask me before (?:step|task|stage|item)?\s*(\d+(?:\.\d+)*)\b", re.IGNORECASE
)
BEFORE_TR = re.compile(r"(\d+(?:\.\d+)*)[.)]?\s+\S+\s+önce\s+(?:bana\s+)?sor\b", re.IGNORECASE)
# A parked step starts only on a sentence that says nothing else: yes words, go-on words, the
# step's own words and number, and polite fillers, in either order. Anything else is a request.
YES_WORDS = frozenset({"yes", "yeah", "ok", "okay", "sure", "evet", "tamam", "olur", "onay"})
GO_WORDS = frozenset(
    {
        "go",
        "on",
        "continue",
        "proceed",
        "start",
        "run",
        "do",
        "devam",
        "et",
        "git",
        "yap",
        "başla",
        "başlat",
    }
)
STEP_WORDS = frozenset(
    {
        "step",
        "stage",
        "task",
        "adım",
        "adımı",
        "adımdan",
        "aşama",
        "aşamayı",
        "aşamadan",
        "görev",
        "görevi",
        "görevden",
    }
)
FILLERS = frozenset({"please", "lütfen", "peki", "pekala", "hadi", "the"})
WORD = re.compile(r"[^\W\d_]+|\d+(?:\.\d+)*")
NUMBER = re.compile(r"\d+(?:\.\d+)*")


def split_mark(title: str) -> Tuple[str, bool]:
    """A step title without its "[ask]" mark, and whether it had one."""
    if ASK_MARK.search(title):
        return ASK_MARK.sub("", title).rstrip(), True
    return title, False


def before_numbers(text: str) -> List[str]:
    """The step numbers a short sentence asks before, such as "ask me before step 3"; none otherwise."""
    if len(text) > MAX_SENTENCE:
        return []
    found = BEFORE_EN.findall(text) + BEFORE_TR.findall(text)
    return list(dict.fromkeys(found))


def is_yes(text: str, number: str = "", title: str = "") -> bool:
    """A short sentence that is only yes or go-on words, the step's number and words, and fillers:
    "yes, go on", "2. adımı yap, evet". It needs a yes or go-on word; anything else is a request."""
    if len(text) > MAX_SENTENCE:
        return False
    words = [word.lower() for word in WORD.findall(text)]
    if not words:
        return False
    allowed = set(title_words(title)) | ({number.lower()} if number else set())
    known = YES_WORDS | GO_WORDS | STEP_WORDS | FILLERS | allowed
    if any(word not in known for word in words):
        return False
    return any(word in YES_WORDS or word in GO_WORDS for word in words)


def title_words(title: str) -> List[str]:
    return [word.lower() for word in WORD.findall(title)]


def _path(root: Path) -> Path:
    digest = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()
    return config_root() / "asks" / f"{digest}.json"


def load(root: Path) -> Dict[str, Any]:
    try:
        data = json.loads(_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    return {
        "before": [str(item) for item in data.get("before", [])],
        "allowed": [str(item) for item in data.get("allowed", [])],
        "waiting": data.get("waiting") if isinstance(data.get("waiting"), str) else None,
        "title": data.get("title") if isinstance(data.get("title"), str) else "",
    }


def save(root: Path, data: Dict[str, Any]) -> None:
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))


def mark_before(root: Path, numbers: List[str]) -> None:
    data = load(root)
    data["before"] = list(dict.fromkeys([*data["before"], *numbers]))
    save(root, data)


def wants_yes(root: Path, key: str, number: str, marked: bool) -> bool:
    """Whether a step must wait for a yes: it has the mark, or a sentence named its number."""
    data = load(root)
    if key in data["allowed"]:
        return False
    return marked or number in data["before"]


def park(root: Path, key: str, title: str = "") -> None:
    data = load(root)
    data["waiting"] = key
    data["title"] = title
    save(root, data)


def allow(root: Path, key: str, number: str) -> None:
    """The yes for one step: it runs now, and a "before" sentence for it is used up."""
    data = load(root)
    data["allowed"] = list(dict.fromkeys([*data["allowed"], key]))
    data["before"] = [item for item in data["before"] if item != number]
    if data["waiting"] == key:
        data["waiting"] = None
    save(root, data)


def waiting(root: Path) -> Optional[str]:
    return load(root)["waiting"]


def answer(root: Path, text: str) -> Optional[str]:
    """The key of the parked step that a yes sentence allows, or None. A sentence with a number
    allows only the parked step with that number."""
    key = waiting(root)
    if key is None:
        return None
    number = key.rsplit(":", 1)[-1]
    if not is_yes(text, number, load(root).get("title", "")):
        return None
    allow(root, key, number)
    return key
