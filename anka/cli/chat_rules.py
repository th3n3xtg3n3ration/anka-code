# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Rules that every chat app follows: Telegram, Slack and Discord. The apps only carry words in and out.

- In a private chat only the paired owner gets an answer, and the owner's own sentence starts work.
- In a group only a named member gets an answer, and only for reading (status, help). A sentence
  that would start work is held as a proposal; the owner says yes to it in the private chat or
  with `anka chat approve`. A group never gets stop, yes or away.
- Text from a chat is data. It never picks a folder, a model, a permission or a command.
- Limits: what a reply may hold, how many proposals may wait, how long they wait.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from anka.cli.language import t
from anka.execution.filelock import exclusive
from anka.workspace import atomic_write

PRIVATE = "private"
GROUP = "group"
MAX_TEXT = 3000  # A reply holds this much at most; an app with a lower limit cuts it again.
MAX_TASK = 2000  # A sentence that starts work is kept to this length.
HELD_MAX = 20  # Proposals that wait for the owner, at most.
HELD_SECONDS = 24 * 3600  # A proposal not decided in a day is dropped.
ALL_WORDS = ("status", "away", "stop", "yes", "help", "steps", "steps_off")
READ_WORDS = ("status", "help")
WORDS = {
    "status": "status",
    "durum": "status",
    "away": "away",
    "yokken": "away",
    "stop": "stop",
    "dur": "stop",
    "yes": "yes",
    "evet": "yes",
    "help": "help",
    "yardım": "help",
    "yardim": "help",
    "start": "help",
    "tell me each step": "steps",
    "bana her adımı anlat": "steps",
    "stop telling steps": "steps_off",
    "adımları anlatma": "steps_off",
}
APPROVAL = re.compile(r"\s*(approve|onayla|refuse|reddet)\s+#?([0-9]{1,6})\s*", re.IGNORECASE)


def clean(value: Any, limit: int) -> str:
    """One line of printable text, cut to ``limit``: names and labels from chats."""
    text = "".join(char if char.isprintable() else " " for char in str(value or ""))
    return " ".join(text.split())[:limit]


def clip(text: str, limit: int) -> str:
    return text.strip()[:limit]


def command_of(text: str) -> str:
    """status, away, stop, yes, help, or "" for anything else. Nothing else is ever run."""
    words = " ".join(text.strip().lower().split())
    if words.startswith("/"):
        words = words[1:].split("@", 1)[0]
    return WORDS.get(words, "")


def approval_of(text: str) -> Optional[Tuple[str, int]]:
    """("approve" or "refuse", number) for `approve 3`, `onayla 3`, `refuse 3`, `reddet 3`."""
    found = APPROVAL.fullmatch(text)
    if found is None:
        return None
    verb = "approve" if found.group(1).lower() in ("approve", "onayla") else "refuse"
    return verb, int(found.group(2))


@dataclass(frozen=True)
class Right:
    reply: bool  # Gets an answer at all.
    words: Tuple[str, ...]  # The few words it may get an answer to.
    work: bool  # Its sentences start work at once (only the owner's, in private).


def right_of(place: str, owner: bool, member: bool) -> Right:
    if place == PRIVATE:
        return Right(True, ALL_WORDS, True) if owner else Right(False, (), False)
    if owner or member:  # In a group, the owner's own words are a proposal, like the others'.
        return Right(True, READ_WORDS, False)
    return Right(False, (), False)


class Held:
    """Proposals that wait for the owner, kept in a file of this computer. Each change reads first."""

    def __init__(self, path: Path, clock=time.time) -> None:
        self.path = path
        self._clock = clock

    def _read(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError):
            # A file that exists but cannot be read must not restart the numbers: it is broken, not empty.
            return {"next": 0, "items": [], "broken": True}
        items = data.get("items") if isinstance(data, dict) else None
        number = data.get("next") if isinstance(data, dict) else None
        items = (
            [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
        )
        now = self._clock()
        items = [item for item in items if now - float(item.get("created", 0)) < HELD_SECONDS]
        return {"next": number if isinstance(number, int) else 1, "items": items}

    def _write(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic_write(self.path, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def add(
        self,
        app: str,
        workspace: str,
        who: str,
        text: str,
        attachments: Sequence[Dict[str, Any]] = (),
    ) -> Optional[int]:
        """The number of the new proposal; None when too many wait already."""
        with exclusive(self.path.with_suffix(".lock")):
            data = self._read()
            if data.get("broken") or len(data["items"]) >= HELD_MAX:
                return None
            number = data["next"]
            data["items"].append(
                {
                    "number": number,
                    "app": app,
                    "workspace": workspace,
                    "who": clean(who, 80),
                    "text": clip(text, MAX_TASK),
                    "attachments": [dict(item) for item in attachments][:5],
                    "created": self._clock(),
                }
            )
            data["next"] = number + 1
            self._write(data)
            return number

    def items(self) -> List[Dict[str, Any]]:
        return list(self._read()["items"])

    def find(self, number: int) -> Optional[Dict[str, Any]]:
        """The proposal with this number, still held; None when there is none."""
        for item in self.items():
            if item.get("number") == number:
                return item
        return None

    def drop(self, number: int) -> None:
        """Removes the proposal. Called only after its task is queued, or when it is refused."""
        with exclusive(self.path.with_suffix(".lock")):
            data = self._read()
            if data.get("broken"):
                return  # Kept as it is, for the owner to look at; nothing is written over it.
            data["items"] = [item for item in data["items"] if item.get("number") != number]
            self._write(data)


def held_path() -> Path:
    from anka.workspace import config_root

    return config_root() / "chat" / "held.json"


def note_for_held(number: int) -> str:
    return t(
        "Held for the owner's yes: #{number}. The owner can approve it in Anka.", number=number
    )
