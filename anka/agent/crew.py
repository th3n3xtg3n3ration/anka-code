# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Crew mode: several helpers work on one aim, each with its own role, and may ask one another.

What one member writes is data for the others: a question, an answer or a result. It is never an
order, and it gives no right. The limits (rounds, questions per member, money, time) come from the
user's settings. This module calls no model: anka/cli/crew_run.py does, and the rules are tested
here without one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from anka.cli.language import t

MAX_MEMBERS = 4
MAX_AIM_CHARS = 600
MAX_QUESTION_CHARS = 400
MAX_ANSWER_CHARS = 1_500
MAX_INBOX_CHARS = 3_000  # Of the questions and answers one member is given in one turn.
MAX_ROUNDS = 4
MAX_QUESTIONS = 5

# Texts the model reads back when a question is refused; the console does not show them.
NO_SUCH_MEMBER = "There is no teammate named {name}"
SELF_QUESTION = "A member does not ask itself"
EMPTY_QUESTION = "The question is empty"
REPEATED = "This question was asked already in this crew run"
TOO_MANY = "This member has asked {limit} questions already"


class TeamError(ValueError):
    """A question the rules refuse. The template is for the translation of the console."""

    def __init__(self, template: str, **values: Any) -> None:
        super().__init__(template.format(**values) if values else template)
        self.template, self.values = template, values


@dataclass(frozen=True)
class Limits:
    """What one crew run may use. The user's settings give these; the defaults are small."""

    # A question takes two rounds to use: one to ask and get it answered, one to read the answer.
    rounds: int = 3
    questions: int = 2  # Per member, in all.
    seconds: float = 600.0
    budget: float = 2.0  # USD, for the whole run.


@dataclass
class Message:
    number: int
    round: int
    kind: str  # "question" or "answer"
    sender: str
    to: str
    text: str
    answered: bool = False  # A question that its member has answered.
    delivered: bool = False  # An answer that its asker has been given.


@dataclass(frozen=True)
class Reply:
    """What a member wrote in its turn, read from the form it was asked to use."""

    reply: str = ""
    ask: Optional[Tuple[str, str]] = None
    done: bool = False
    result: str = ""
    in_form: bool = True


def normal(text: Any) -> str:
    """A question as compared with another: spaces, capitals and the last marks do not count."""
    return " ".join(str(text or "").split()).casefold().rstrip("?.! ")


def clip(text: Any, limit: int) -> str:
    """One line of text, cut to a limit with a mark that says so."""
    line = " ".join(str(text or "").split())
    return line if len(line) <= limit else line[: limit - 1] + "…"


def parse_reply(text: str) -> Reply:
    """The model's reply as a Reply. Anything not in the form is taken as a finished result, so a
    member that does not follow the form cannot keep the crew going."""
    body = str(text or "").strip()
    start, end = body.find("{"), body.rfind("}")
    data: Any = None
    if 0 <= start < end:
        try:
            data = json.loads(body[start : end + 1])
        except ValueError:
            data = None
    if not isinstance(data, dict):
        return Reply(result=clip(body, MAX_ANSWER_CHARS), done=True, in_form=False)
    ask = data.get("ask")
    pair = None
    if isinstance(ask, dict) and str(ask.get("to") or "").strip():
        pair = (str(ask.get("to")).strip(), str(ask.get("question") or ""))
    return Reply(
        reply=clip(data.get("reply"), MAX_ANSWER_CHARS),
        ask=pair,
        done=data.get("done") is True,
        result=clip(data.get("result"), MAX_ANSWER_CHARS),
    )


class Board:
    """The questions and answers of one crew run, and what the rules allow of them."""

    def __init__(self, members: Sequence[str], limits: Limits) -> None:
        names = list(members)
        if not 1 <= len(names) <= MAX_MEMBERS or len(set(names)) != len(names):
            raise ValueError(t("A crew has one to {limit} different members", limit=MAX_MEMBERS))
        self.members = tuple(names)
        self.limits = limits
        self.messages: List[Message] = []
        self._asked: Dict[str, int] = {}
        self._texts: set = set()

    def ask(self, sender: str, to: str, text: Any, round_no: int) -> Message:
        """Record one question. It is refused when it goes nowhere, asks oneself, is empty, comes
        round again, or the member has used its questions."""
        if to == sender:
            raise TeamError(SELF_QUESTION)
        if to not in self.members:
            raise TeamError(NO_SUCH_MEMBER, name=to)
        question = clip(text, MAX_QUESTION_CHARS)
        key = normal(question)
        if not key:
            raise TeamError(EMPTY_QUESTION)
        if key in self._texts:
            raise TeamError(REPEATED)
        if self._asked.get(sender, 0) >= self.limits.questions:
            raise TeamError(TOO_MANY, limit=self.limits.questions)
        self._asked[sender] = self._asked.get(sender, 0) + 1
        self._texts.add(key)
        return self._add("question", round_no, sender, to, question)

    def inbox(self, name: str) -> List[Message]:
        """The questions to a member that it has not answered yet."""
        return [
            m for m in self.messages if m.kind == "question" and m.to == name and not m.answered
        ]

    def answers_for(self, name: str) -> List[Message]:
        """The answers to the questions of a member that its asker has not been given yet."""
        return [m for m in self.messages if m.kind == "answer" and m.to == name and not m.delivered]

    def answer(self, name: str, round_no: int, reply: str, numbers: Sequence[int]) -> List[Message]:
        """A member answers its questions with one reply; each asker gets it. Only the questions
        numbered in ``numbers`` are answered: those it was given, not ones asked since."""
        given = []
        for question in self.inbox(name):
            if question.number not in numbers:
                continue
            question.answered = True
            text = clip(reply, MAX_ANSWER_CHARS)
            given.append(self._add("answer", round_no, name, question.sender, text))
        return given

    def mark_delivered(self, name: str) -> None:
        for message in self.answers_for(name):
            message.delivered = True

    def _add(self, kind: str, round_no: int, sender: str, to: str, text: str) -> Message:
        message = Message(len(self.messages) + 1, round_no, kind, sender, to, text)
        self.messages.append(message)
        return message


def inbox_text(board: Board, name: str) -> str:
    """What one member reads of the others at the start of its turn: its questions and the answers
    to its own. All of it is data, marked as such, and cut to a limit."""
    questions = [
        f'<question from="{m.sender}">{_fence(m.text)}</question>' for m in board.inbox(name)
    ]
    answers = [
        f'<answer from="{m.sender}">{_fence(m.text)}</answer>' for m in board.answers_for(name)
    ]
    body = "\n".join(
        [
            "<questions_to_you>",
            *(questions or ["none"]),
            "</questions_to_you>",
            "<answers_to_your_questions>",
            *(answers or ["none"]),
            "</answers_to_your_questions>",
        ]
    )
    return body[:MAX_INBOX_CHARS]


def _fence(text: str) -> str:
    """Text from a teammate cannot close the tags it sits in."""
    return str(text).replace("</", "<\u2215")


def finished(board: Board, results: Dict[str, Reply], name: str) -> bool:
    """A member is finished when it said so, and nothing waits for it: no question to answer and
    no answer it has not read yet."""
    reply = results.get(name)
    return bool(reply and reply.done and not board.inbox(name) and not board.answers_for(name))


def spent_out(limits: Limits, spent: float) -> bool:
    return spent >= limits.budget


def clamp(limits: Limits) -> Limits:
    """Limits from the settings, kept inside what the rules can hold."""
    return Limits(
        rounds=min(max(1, limits.rounds), MAX_ROUNDS),
        questions=min(max(0, limits.questions), MAX_QUESTIONS),
        seconds=max(1.0, limits.seconds),
        budget=max(0.0, limits.budget),
    )
