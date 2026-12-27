# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Answers to a waiting task from the paired phone, off unless the owner switches them on.

The phone shows what a task waits for, whole (secrets masked), with Allow once and Refuse. It may
answer only what the chat answers may too (anka/execution/away_answers.py), and only:

- while the owner has switched answers on in the terminal of `anka phone` (each run starts off);
- from the paired phone (the cookie; the origin and the token are checked by the server);
- while no tunnel runs, or for the tunnel the owner named ("answers on tunnel");
- once per question, within ten minutes of the question first being shown on the phone;
- only if the question is still the same one (its fingerprint) and still answerable on arrival.

Every answer is kept with the origin "phone" and printed in the terminal.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from anka.cli.language import t
from anka.execution.away_answers import chat_sentence, eligible_reason
from anka.execution.parking import fingerprint, question_sentence
from anka.kernel.store import WAITING
from anka.screen.phone_texts import TEXTS

OFFER_SECONDS = 600.0  # Ten minutes from the first time the phone shows a question.
GRANT_SECONDS = 600.0  # The yes holds for ten minutes, then it lapses unused.
MAX_ITEMS = 20
TASK = re.compile(r"task-[0-9a-f]{10}")
DIGEST = re.compile(r"[0-9a-f]{64}")
VERBS = ("allow", "no")


def _say(key: str) -> str:
    return t(TEXTS[key])


@dataclass
class _Offer:
    first: float
    used: bool = False


class PhoneAnswers:
    """The answers of one `anka phone` run. The server's lock is not needed: this has its own."""

    def __init__(self, server: Any, clock: Callable[[], float] = time.time) -> None:
        self.server = server
        self.clock = clock
        self.on = False
        self.tunnel_grant = ""  # The tunnel the owner allowed answers for, if one was named.
        self._offers: Dict[Tuple[str, str], _Offer] = {}
        self._lock = threading.Lock()

    # The owner's switch ------------------------------------------------------------

    def switch(self, state: str) -> str:
        """ "on", "off" or "on tunnel"; the key of the words the terminal shows (phone_texts)."""
        if state == "off":
            self.on, self.tunnel_grant = False, ""
            return "answers_off"
        current = self.server.tunnel_id()
        if state == "on" and current:
            return "answers_tunnel_refused"
        if state == "on tunnel":
            if not current:
                return "answers_no_tunnel"
            self.on, self.tunnel_grant = True, current
            return "answers_on_tunnel"
        self.on, self.tunnel_grant = True, ""
        return "answers_on"

    def blocked(self) -> str:
        """ "" when answers may come now; otherwise the key of the reason (phone_texts)."""
        current = self.server.tunnel_id()
        if self.tunnel_grant and current != self.tunnel_grant:
            self.on, self.tunnel_grant = False, ""  # That tunnel ended, and its yes with it.
            return "answers_off"
        if current and current != self.tunnel_grant:
            return "answers_tunnel_blocked"
        return ""

    # What the page shows ----------------------------------------------------------

    def listing(self) -> Dict[str, Any]:
        """The waiting questions of this project, for the page. Looking creates nothing."""
        if not self.on or self.blocked():
            return {"on": False, "reason": self.on and self.blocked() or "answers_off", "items": []}
        items: List[Dict[str, Any]] = []
        if not self.server.tasks_path.exists():
            return {"on": True, "reason": "", "items": items}
        now = self.clock()
        for row in self.server.store.list(self.server.workspace, limit=MAX_ITEMS):
            if row.status != WAITING or not row.question:
                continue
            question = row.question
            digest = fingerprint(question)
            sentence = (
                None
                if eligible_reason(question, self.server.workspace)
                else chat_sentence(question, self.server.workspace)
            )
            if sentence is None:
                items.append(self._item(row.id, question_sentence(question), "", "computer"))
                continue
            with self._lock:
                offer = self._offers.setdefault((row.id, digest), _Offer(now))
                live = not offer.used and now - offer.first < OFFER_SECONDS
            if live:
                items.append(self._item(row.id, sentence, digest, "answer"))
            else:
                items.append(self._item(row.id, sentence, "", "computer"))
        return {"on": True, "reason": "", "items": items}

    @staticmethod
    def _item(task: str, text: str, digest: str, kind: str) -> Dict[str, Any]:
        answerable = kind == "answer"
        return {
            "task": task,
            "text": text,
            "answerable": answerable,
            "fingerprint": digest if answerable else "",
            "note": "" if answerable else _say("answers_computer"),
        }

    # Answers ----------------------------------------------------------------------

    def answer(self, body: Dict[str, Any]) -> Tuple[int, str]:
        """(status, words for the page). Every check runs again here; the page is not trusted."""
        if not self.on:
            return 403, _say("answers_off")
        reason = self.blocked()
        if reason:
            return 403, _say(reason)
        task, digest, verb = body.get("task"), body.get("fingerprint"), body.get("verb")
        if not (
            isinstance(task, str)
            and isinstance(digest, str)
            and isinstance(verb, str)
            and TASK.fullmatch(task)
            and DIGEST.fullmatch(digest)
            and verb in VERBS
        ):
            return 400, _say("answers_bad")
        gone = _say("answers_gone")
        now = self.clock()
        with self._lock:  # The check and the mark are one step: two answers, one win.
            offer = self._offers.get((task, digest))
            if offer is None or offer.used or now - offer.first >= OFFER_SECONDS:
                return 409, gone
            offer.used = True
        return self._apply(task, digest, verb, gone)

    def _apply(self, task: str, digest: str, verb: str, gone: str) -> Tuple[int, str]:
        try:
            row = self.server.store.get(task)
        except Exception:
            return 409, gone
        workspace = self.server.workspace
        if (
            Path(row.workspace).resolve() != workspace
            or row.status != WAITING
            or not row.question
            or fingerprint(row.question) != digest
            or eligible_reason(row.question, workspace)
            or chat_sentence(row.question, workspace) is None
        ):
            return 409, gone
        allow = verb == "allow"
        try:
            self.server.store.answer(task, allow, origin="phone", grant_seconds=GRANT_SECONDS)
        except ValueError:
            return 409, gone
        self.server.announce(
            t(
                "{time}  answer from phone: {verb} {id}",
                time=time.strftime("%H:%M:%S"),
                verb=verb,
                id=task,
            )
        )
        return 200, _say("answers_allowed" if allow else "answers_refused")
