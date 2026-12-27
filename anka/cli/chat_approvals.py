# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Answers to a waiting task from a paired chat app, off unless the user switches them on.

A task that waits for an answer tells the owner, in the private chat, what it wants, with a code made
for exactly that action (the fingerprint of anka/execution/parking.py). The owner answers
``allow CODE`` (once) or ``no CODE``. The code is good for ten minutes and for one answer.

A chat may answer only an edit inside the project, or a plain test or lint command with no shell
operators that the danger rules do not name as irreversible. Everything else (deletions, money,
sending, keys and private files, anything outside the project, conflicts, rules, and any time a
company rule is in force) is answered at the computer. Only the owner's private chat counts.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from anka.cli.chat_rules import MAX_TEXT
from anka.cli.language import t
from anka.execution.away_answers import (  # The rules are shared with the phone; re-exported here.
    chat_sentence,
    eligible_reason,
)
from anka.execution.filelock import exclusive
from anka.execution.parking import fingerprint, question_sentence
from anka.kernel.store import WAITING, TaskStore
from anka.workspace import atomic_write, config_root

_clock: Callable[[], float] = time.time  # One clock for offers and answers; tests replace it.
CODE_SECONDS = 10 * 60  # The code, and the grant a chat answer makes, last this long.
KEEP_SECONDS = (
    24 * 3600
)  # A record of a question that is only pointed at the computer is kept a day.
ROUND_SECONDS = 5.0
ANSWER = re.compile(r"\s*(allow|izin ver|no|hayır)\s+([0-9a-f]{8})\s*", re.IGNORECASE)


def enabled(state: Dict[str, Any]) -> bool:
    """Only the user's switch in the terminal turns chat answers on; the default is off."""
    return state.get("approvals") is True


def offers_path() -> Path:
    return config_root() / "chat" / "approvals.json"


class Offers:
    """The questions that were offered, by code. Each change reads the file again under a lock."""

    def __init__(self, path: Path, clock: Optional[Callable[[], float]] = None) -> None:
        self.path = path
        self._clock = clock or (lambda: _clock())

    def _read(self) -> List[Dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            return []  # Nothing is answered from a damaged record; nothing is written over it either.
        items = data.get("items") if isinstance(data, dict) else None
        now = self._clock()
        return (
            [
                i
                for i in items
                if isinstance(i, dict) and now - float(i.get("created", 0)) < KEEP_SECONDS
            ]
            if isinstance(items, list)
            else []
        )

    def _write(self, items: List[Dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic_write(self.path, json.dumps({"items": items}, ensure_ascii=False).encode("utf-8"))

    def has(self, task_id: str, fingerprint_text: str) -> bool:
        return any(
            i.get("task_id") == task_id and i.get("fingerprint") == fingerprint_text
            for i in self._read()
        )

    def add(self, item: Dict[str, Any]) -> None:
        with exclusive(self.path.with_suffix(".lock")):
            items = self._read()
            items.append(dict(item, created=self._clock()))
            self._write(items)

    def forget(self, task_id: str, fingerprint_text: str) -> None:
        """Drops an offer whose question was never delivered, so that it is asked anew."""
        with exclusive(self.path.with_suffix(".lock")):
            self._write(
                [
                    i
                    for i in self._read()
                    if not (
                        i.get("task_id") == task_id and i.get("fingerprint") == fingerprint_text
                    )
                ]
            )

    def take(self, code: str, app: str) -> Optional[Dict[str, Any]]:
        """The live answerable item with this code, removed so that it works once; None otherwise."""
        with exclusive(self.path.with_suffix(".lock")):
            items = self._read()
            now = self._clock()
            found = [
                i
                for i in items
                if i.get("code") == code
                and i.get("app") == app
                and i.get("kind") == "answer"
                and now - float(i.get("created", 0)) < CODE_SECONDS
            ]
            if not found:
                return None
            self._write([i for i in items if i is not found[0]])
            return found[0]


def offer_round(
    app: str,
    workspace: Path,
    link: Any,
    chat: str,
    state: Dict[str, Any],
    offers: Optional[Offers] = None,
    outbox: Any = None,
) -> int:
    """Tells the owner about each task that waits here, once per question. The count sent."""
    if not enabled(state) or not chat:
        return 0
    book = offers or Offers(offers_path())
    sent = 0
    for row in TaskStore().list(workspace, limit=50):
        if row.status != WAITING or not row.question:
            continue
        question = row.question
        digest = fingerprint(question)
        if book.has(row.id, digest):
            continue
        reason = eligible_reason(question, workspace)
        sentence = chat_sentence(question, workspace) if not reason else None
        if sentence is None:
            text = t(
                "Anka waits for you: {sentence}. Answer it at the computer.",
                sentence=question_sentence(question),
            )
            book.add(
                {
                    "task_id": row.id,
                    "app": app,
                    "fingerprint": digest,
                    "kind": "computer",
                    "code": "",
                }
            )
        else:
            code = digest[:8]
            text = t(
                "Anka waits for you: {sentence}. Answer: allow {code} (once), or no {code}. Good for 10 minutes.",
                sentence=sentence,
                code=code,
            )
            book.add(
                {
                    "task_id": row.id,
                    "app": app,
                    "fingerprint": digest,
                    "kind": "answer",
                    "code": code,
                    "workspace": str(workspace),
                }
            )
        if outbox is None:
            link.send(chat, text[:MAX_TEXT])
        else:  # Kept first; a question not delivered is dropped at the next send and asked anew.
            ref = {"task_id": row.id, "fingerprint": digest}
            outbox.deliver(app, link.send, chat, text[:MAX_TEXT], kind="question", ref=ref)
        sent += 1
    return sent


def answer(app: str, workspace: Path, verb: str, code: str, offers: Optional[Offers] = None) -> str:
    """Allows once or refuses the question with this code; the words the owner gets back."""
    book = offers or Offers(offers_path())
    item = book.take(code, app)
    if item is None:
        return t("No question waits with this code, or the code is over 10 minutes old.")
    store = TaskStore()
    try:
        row = store.get(item["task_id"])
    except Exception:
        return t("That question changed or is gone. Answer it at the computer.")
    if (
        row.status != WAITING
        or not row.question
        or fingerprint(row.question) != item["fingerprint"]
        or eligible_reason(row.question, Path(row.workspace))
    ):
        return t("That question changed or is gone. Answer it at the computer.")
    allow = verb.lower() in ("allow", "izin ver")
    store.answer(row.id, allow, origin="chat", grant_seconds=CODE_SECONDS)
    return t("Allowed once.") if allow else t("Refused.")


@dataclass(frozen=True)
class Spoken:
    verb: str
    code: str


def spoken_of(text: str) -> Optional[Spoken]:
    found = ANSWER.fullmatch(text)
    if found is None:
        return None
    verb = "allow" if found.group(1).lower() in ("allow", "izin ver") else "no"
    return Spoken(verb, found.group(2).lower())


def run_offers(
    app: str,
    workspace: Path,
    link: Any,
    chat: str,
    load_state: Callable[[], Dict[str, Any]],
    should_stop: Callable[[], bool],
    echo: Callable[[str], None],
    outbox: Any = None,
) -> threading.Thread:
    """A thread that tells the owner about waiting tasks every few seconds, until stopped."""

    def loop() -> None:
        while not should_stop():
            try:
                offer_round(app, workspace, link, chat, load_state(), outbox=outbox)
            except Exception:  # A busy store is tried again in a few seconds.
                echo(t("{app}: waiting questions could not be read just now", app=app))
            time.sleep(ROUND_SECONDS)

    thread = threading.Thread(target=loop, name=f"anka-chat-offers-{app}", daemon=True)
    thread.start()
    return thread
