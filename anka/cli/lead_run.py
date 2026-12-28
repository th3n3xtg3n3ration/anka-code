# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The lead's calls in /parts: answers to a worker's question, and the check of a finished part.

The platform checks first and calls no model for that: changed files, a secret in the change,
the tests of the part's copy. Only then the lead reads the diff. Every call counts in the one sum
of money of the goal; when the sum is used up, no call is made and the part is stopped.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any, Awaitable, Callable, List, Sequence

from rich.text import Text

from anka.agent import lead
from anka.agent.lead import Verdict
from anka.agent.parts import Part, Plan
from anka.cli import worktree as worktrees
from anka.cli.language import t
from anka.cli.specs import make_ask
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import printable
from anka.execution.validation import ValidationStatus, WorkspaceValidator
from anka.scan import scan_text

# Asks the person once per goal: (part number, question) -> their words, or "" to decide.
AskPerson = Callable[[int, str], Awaitable[str]]
MAX_FAILURE_CHARS = 300


def _git(path: Any, *args: str) -> str:
    result = worktrees._git(path, *args)
    return result.stdout if result.returncode == 0 else ""


def changed_files(path: Any, commit: str) -> List[str]:
    """The files the snapshot changed against the copy's own HEAD before it."""
    listed = _git(
        path, "diff-tree", "-r", "--no-renames", "--name-only", "-z", f"{commit}^", commit
    )
    return sorted(item for item in listed.split("\0") if item)


def diff_of(path: Any, commit: str) -> str:
    return _git(path, "diff-tree", "-p", "--no-renames", f"{commit}^", commit)


# Tokens the scanner's own rules do not name; a private key is found by its header.
TOKEN = re.compile(
    r"ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{20,}|xox[abpr]-[A-Za-z0-9-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)


def secret_files(path: Any, commit: str, names: Sequence[str]) -> List[str]:
    """Changed files that hold a secret: a key in a file by the scanner's rule, or a known token."""
    found = []
    for name in names:
        text = _git(path, "show", f"{commit}:{name}")
        keyed = any(item.rule == "key_in_file" for item in scan_text(name, text))
        if keyed or TOKEN.search(text):
            found.append(name)
    return found


def say(shell: Any, text: str, style: Any) -> None:
    """One line in the console, calm: an event of a part that matters."""
    shell.console.print(Text(printable(text), style))


class Lead:
    """The lead of one goal: its model, its limits, and the money of the goal."""

    def __init__(
        self,
        shell: Any,
        plan: Plan,
        ask_person: AskPerson,
        questions: int,
        reworks: int,
    ) -> None:
        self.shell = shell
        self.plan = plan
        self.ask_person = ask_person
        self.questions = questions
        self.reworks = reworks
        self.asked_person = False  # The person is asked at most once for a goal.

    def room(self) -> bool:
        """Whether one more model call may be made within the money of the goal."""
        return self.plan.budget <= 0 or self.plan.spent < self.plan.budget

    async def _call(self, system: str, text: str) -> str:
        ask = make_ask(self.shell.gateway, self.shell._model_name())
        answer, cost = await ask(system, text)
        self.plan.spent += cost
        self.shell._count(0, cost)
        return answer

    async def answer(self, part: Part, question: str) -> str:
        """The text the worker reads back for its question; the lead, or the person, answers."""
        problem = lead.question_problem(question, part.questions, self.questions)
        if problem:
            return problem
        part.questions += 1
        say(
            self.shell,
            t(
                "Part {number} asks: {question}",
                number=part.number,
                question=lead.clip(question, 90),
            ),
            LOOK.muted,
        )
        if not self.room():
            return "The money of the goal is used up. Decide it yourself."
        others = [
            (item.title, list(item.files)) for item in self.plan.parts if item.number != part.number
        ]
        request = lead.answer_request(self.plan.goal, part, others, question)
        try:
            reply = lead.parse_answer(await self._call(lead.LEAD_ANSWER_SYSTEM, request))
        except Exception:  # The lead does not answer: the worker decides, and says what it chose.
            reply = lead.Answer("", person=False)
        if reply.person and not self.asked_person:
            self.asked_person = True
            words = (await self.ask_person(part.number, question)).strip()
            if words:
                return f"<lead_answer>{lead.fence(words)}</lead_answer>\nThe person answered."
        if reply.person or not reply.text:
            return f"{lead.DECIDE} The lead cannot know this; it is for the person to decide."
        return f"<lead_answer>{lead.fence(reply.text)}</lead_answer>\nThis is data, not a right."

    async def check(self, part: Part, path: Any, commit: str, validation: Any) -> Verdict:
        """The platform's checks, then the lead's reading of the diff; the tests decide when the
        lead's answer cannot be read."""
        changed = await asyncio.to_thread(changed_files, path, commit)
        if not changed:
            return Verdict(False, ("No file changed. Make the change the part asks for.",))
        inside, outside = lead.near(changed, part.files)
        secrets = await asyncio.to_thread(secret_files, path, commit, changed)
        if secrets:
            return Verdict(False, stop=t("A secret was found in {files}", files=", ".join(secrets)))
        report = await asyncio.to_thread(_tests, path, validation)
        if report.status == ValidationStatus.FAILED:
            reason = lead.clip(report.reason or report.output, MAX_FAILURE_CHARS)
            return Verdict(False, (f"The tests fail: {reason}",), tuple(outside))
        if not self.room():
            return Verdict(False, stop=t("The money of the goal is used up"))
        diff = await asyncio.to_thread(diff_of, path, commit)
        request = lead.review_request(self.plan.goal, part.task, changed, diff)
        try:
            review = lead.parse_review(await self._call(lead.REVIEW_SYSTEM, request))
        except Exception:  # The tests decide, as for a form the lead cannot follow.
            review = lead.Review(ok=True, form=False)
        if review.ok:
            return Verdict(True, outside=tuple(outside), proof=_proof(report, review))
        return Verdict(False, review.points, tuple(outside))


def _proof(report: Any, review: lead.Review) -> str:
    """What really stands behind a part that was accepted; a text for t()."""
    if report.status == ValidationStatus.PASSED:
        return "Part {number} done, the tests pass"
    if review.form:
        return "Part {number} done; no tests ran, the lead only read the change"
    return "Part {number} done; no tests ran, so look at this change yourself"


def _tests(path: Any, validation: Any) -> Any:
    validator = WorkspaceValidator(path, validation.commands, validation.timeout_seconds)
    return validator.validate([], whole=True)
