# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The two tools that let the model see other open conversations and write to one of them.

Offered only in an interactive request of the user, and only when another conversation is open.
The first message to a conversation in this one is asked about, by name. A message is always a
question (kind "ask"): work is never sent by the model; only the user gives work (/give). When a
message from another conversation was given in the same turn, the model may not send on: that
text is data and never a reason to write to someone else. The inbox refuses a message that was
sent before, and a chain of answers stops at its hop limit.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set

from anka.conversation import inbox, presence
from anka.conversation.session import SessionManager, _write_text

MAX_QUESTION = 800  # Characters the model may send in one question.

LIST_SPEC: Dict[str, Any] = {
    "name": "list_sessions",
    "description": "List the other conversations open now (number, name, project, busy or idle).",
    "parameters": {"type": "object", "properties": {}, "required": []},
}
MESSAGE_SPEC: Dict[str, Any] = {
    "name": "message_session",
    "description": "Ask another open conversation (by its number or name) one question. It answers by itself later; you may not give it work.",
    "parameters": {
        "type": "object",
        "properties": {
            "session": {"type": "string", "description": "The number or name from list_sessions"},
            "question": {"type": "string", "description": "One question, at most 800 characters"},
        },
        "required": ["session", "question"],
    },
}
SPECS: List[Dict[str, Any]] = [LIST_SPEC, MESSAGE_SPEC]


class Talk:
    """What the model may do with other open conversations in one turn of the user."""

    def __init__(
        self,
        manager: SessionManager,
        own: str,
        seen_other: Callable[[], bool],
        workspace: Optional[Path] = None,
    ) -> None:
        self.manager = manager
        self.own = own
        self.seen_other = seen_other  # Whether text of another conversation came into this turn.
        self.workspace = workspace  # The project a background session is started in.
        self.allowed: Set[str] = set()  # Conversations the user said yes to, for this conversation.

    def specs(self) -> List[Dict[str, Any]]:
        """The tools this turn offers: talk needs another open conversation; background sessions do not."""
        out = [START_SPEC, STOP_SPEC]
        return [LIST_SPEC, MESSAGE_SPEC, *out] if self.offered() else out

    def others(self) -> List[presence.Open]:
        return [
            item
            for item in presence.live(self.manager)
            if item.session_id != self.own and not item.own
        ]

    def offered(self) -> bool:
        return bool(self.others())

    async def start_for_model(
        self,
        args: Dict[str, Any],
        ask: Callable[[str, List[str]], Awaitable[Optional[str]]],
        store: Any,
    ) -> str:
        """The model asks to start a background session; the user says yes first, by name."""
        if self.seen_other():
            return "Not started: text from another conversation came into this turn."
        if self.workspace is None:
            return "Not started: no project folder is known here."
        title, work = str(args.get("title", "")), str(args.get("work", ""))
        try:
            budget = float(args.get("budget", 1.0))
        except (TypeError, ValueError):
            return "Not started: the budget is not a number."
        answer = await ask(
            f'Start a background session "{title[:60]}" with budget ${budget:.2f}?', ["yes", "no"]
        )
        if answer != "yes":
            return "Not started: the user did not allow it."
        try:
            task = start(self.manager, self.own, self.workspace, title, work, budget, store)
        except ValueError as exc:
            return f"Not started: {exc}"
        return f"Started. Its number is {task}; it runs while this console is open, one at a time."

    def stop_for_model(self, args: Dict[str, Any], store: Any) -> str:
        try:
            return "Stop asked: " + stop(
                self.manager, self.own, str(args.get("session", "")), store
            )
        except (ValueError, KeyError) as exc:
            return f"Not stopped: {exc}"

    def list_text(self) -> str:
        items = self.others()
        if not items:
            return "No other conversation is open now."
        lines = []
        for number, item in enumerate(items, start=1):
            state = f"working: {item.doing}" if item.busy else "idle"
            project = item.project.rstrip("/").rsplit("/", 1)[-1] or item.project
            lines.append(f"{number}. {item.label[:60]} · {project} · {state}")
        return "\n".join(lines)

    async def message(
        self, args: Dict[str, Any], ask: Callable[[str, List[str]], Awaitable[Optional[str]]]
    ) -> str:
        """Send one question; returns what the model is told. Raises nothing: every refusal is text."""
        if self.seen_other():
            return "Not sent: text from another conversation came into this turn; answer with what you have."
        name = str(args.get("session", "")).strip()
        question = str(args.get("question", "")).strip()
        if not name or not question:
            return "Not sent: say which conversation, and the question."
        if len(question) > MAX_QUESTION:
            return f"Not sent: the question is longer than {MAX_QUESTION} characters."
        found = [item for item in presence.match(self.others(), name)]
        if not found:
            return (
                "Not sent: no other open conversation has that number or name. See list_sessions."
            )
        if len(found) > 1:
            return "Not sent: more than one conversation has that name; use its number."
        target = found[0]
        if target.session_id not in self.allowed:
            answer = await ask(
                f'Send a question to the conversation "{target.label[:60]}"? It is only a question; it changes nothing there.',
                ["yes", "no"],
            )
            if answer != "yes":
                return "Not sent: the user did not allow it."
            self.allowed.add(target.session_id)
        try:
            inbox.send(self.manager, self.own, target.session_id, "ask", question)
        except inbox.InboxError as exc:
            return f"Not sent: {exc}"
        return "Sent. The answer comes back by itself when that conversation has answered."


def broadcast(manager: SessionManager, own: str, targets: List[Any], text: str) -> Dict[str, Any]:
    """One question to each of the open conversations, as data; the answers come back by themselves.

    Returns how many were sent and the names of those that refused (a full inbox, a repeat, a limit).
    Nothing changes in them: a question is never work.
    """
    sent, refused, asked = 0, [], []
    for target in targets:
        try:
            message = inbox.send(manager, own, target.session_id, "ask", text)
            sent += 1
            asked.append({"id": message["id"], "label": target.label[:40]})
        except inbox.InboxError as exc:
            refused.append(f"{target.label[:40]}: {exc}")
    if asked:  # Kept for the summary: one line per conversation, made by the program, no model.
        folder = manager.storage_dir / "broadcast"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write_text(
            folder / f"{own}.json",
            json.dumps(
                {"question": text[:200], "asked": asked, "sent_at": time.time(), "announced": False}
            ),
        )
    return {"sent": sent, "refused": refused}


def _broadcast_record(manager: SessionManager, own: str) -> Optional[Dict[str, Any]]:
    path = manager.storage_dir / "broadcast" / f"{own}.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def _broadcast_answers(
    manager: SessionManager, own: str, record: Dict[str, Any]
) -> List[Optional[str]]:
    """The answer of each conversation asked, in order; None where none came yet."""
    asked = record.get("asked") or []
    answers = inbox.answers_to(manager, own, [str(item.get("id", "")) for item in asked])
    return [answers.get(str(item.get("id", ""))) for item in asked]


def broadcast_lines(manager: SessionManager, own: str) -> List[str]:
    """One line per conversation asked by the last /broadcast: its answer, or that none came yet."""
    record = _broadcast_record(manager, own)
    if record is None:
        return []
    found = _broadcast_answers(manager, own, record)
    return [
        f"{item.get('label', '')}: "
        + ("no answer yet" if answer is None else " ".join(answer.split())[:90])
        for item, answer in zip(record.get("asked") or [], found)
    ]


BROADCAST_WAIT = 600  # Seconds after which the summary comes with the answers there are.


def broadcast_block(manager: SessionManager, own: str, now: Optional[float] = None) -> List[str]:
    """The summary, once: when the last asked conversation answered, or after ten minutes. Else []."""
    record = _broadcast_record(manager, own)
    if record is None or record.get("announced"):
        return []
    now = time.time() if now is None else now
    found = _broadcast_answers(manager, own, record)
    if not found or (
        any(answer is None for answer in found)
        and now - float(record.get("sent_at", now)) < BROADCAST_WAIT
    ):
        return []
    record["announced"] = True
    path = manager.storage_dir / "broadcast" / f"{own}.json"
    _write_text(path, json.dumps(record))
    return broadcast_lines(manager, own)


# Background sessions: a task in the queue (anka/kernel/store.py), run by `anka work` in its own
# copy of the project. Only the tasks this conversation started are stopped by it, and the money
# they may use counts against this conversation's total.
MAX_STARTED = 4  # Background sessions one conversation starts.
MAX_BUDGET = 2.0  # USD for one background session.
MAX_BUDGET_TOTAL = 5.0  # USD for all of them, from one conversation.
MAX_TITLE = 60
START_SPEC: Dict[str, Any] = {
    "name": "start_session",
    "description": "Start a background session for one piece of work, in its own copy of the project. The user must say yes.",
    "parameters": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "A short name for it"},
            "work": {"type": "string", "description": "What it must do, at most 800 characters"},
            "budget": {"type": "number", "description": "Dollars it may spend, at most 2"},
        },
        "required": ["title", "work"],
    },
}
STOP_SPEC: Dict[str, Any] = {
    "name": "stop_session",
    "description": "Ask a background session this conversation started to stop, between its steps.",
    "parameters": {
        "type": "object",
        "properties": {
            "session": {"type": "string", "description": "Its number from start_session"}
        },
        "required": ["session"],
    },
}
SPECS.extend([START_SPEC, STOP_SPEC])


def _started_file(manager: SessionManager, own: str) -> Path:
    manager._validate_session_id(own)
    folder = manager.storage_dir / "started"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder / f"{own}.json"


def started_titles(manager: SessionManager, own: str) -> Dict[str, str]:
    """The task numbers this conversation started, oldest first, with their names; a damaged file gives none.

    The file was a plain list of numbers before names were kept; such a list still reads.
    """
    try:
        data = json.loads(_started_file(manager, own).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(data, list):
        data = {item: "" for item in data if isinstance(item, str)}
    if not isinstance(data, dict):
        return {}
    return {
        key: str(value)[:MAX_TITLE]
        for key, value in data.items()
        if isinstance(key, str) and key.startswith("task-")
    }


def started_ids(manager: SessionManager, own: str) -> List[str]:
    """The task numbers this conversation started, oldest first; a damaged file gives none."""
    return list(started_titles(manager, own))


def session_named(manager: SessionManager, own: str, name: str) -> str:
    """The task number of the session this conversation started and is called ``name``.

    A number is taken as it is. A name must match one session: its whole name, else one whose name
    holds it. Several matches are refused with the names, so the user can say which.
    """
    name = " ".join(str(name).split())
    titles = started_titles(manager, own)
    if name in titles or name.startswith("task-"):
        return name  # A number is checked by its caller: only the sessions it started are its own.
    if not name:
        raise ValueError("Say which session: its name or its number")
    exact = [key for key, title in titles.items() if title.casefold() == name.casefold()]
    found = exact or [key for key, title in titles.items() if name.casefold() in title.casefold()]
    if len(found) == 1:
        return found[0]
    if not found:
        raise ValueError("This conversation started no session with that name")
    raise ValueError("More than one session has that name: " + ", ".join(titles[k] for k in found))


def rename(manager: SessionManager, own: str, name: str, title: str) -> str:
    """Give a session this conversation started another name; only its name here changes."""
    task = session_named(manager, own, name)
    new = " ".join(str(title).split())[:MAX_TITLE]
    if not new:
        raise ValueError("The new name is empty")
    titles = started_titles(manager, own)
    if task not in titles:
        raise ValueError("This conversation did not start that session")
    titles[task] = new
    _write_list(_started_file(manager, own), titles)
    return new


def start(
    manager: SessionManager,
    own: str,
    workspace: Path,
    title: str,
    work: str,
    budget: float,
    store: Any,
) -> str:
    """Queue one background session; returns its task number. Refusals are raised as ValueError."""
    title = " ".join(str(title).split())[:MAX_TITLE]
    work = " ".join(str(work).split())
    if not title or not work:
        raise ValueError("A background session needs a name and its work")
    if len(work) > MAX_QUESTION:
        raise ValueError(f"The work is longer than {MAX_QUESTION} characters")
    if not 0 < budget <= MAX_BUDGET:
        raise ValueError(f"The budget is more than {MAX_BUDGET} dollars for one session")
    titles = started_titles(manager, own)
    ids = list(titles)
    if len(ids) >= MAX_STARTED:
        raise ValueError(f"This conversation started {MAX_STARTED} background sessions already")
    spent = sum(store.get(task).budget_usd for task in ids if _known(store, task))
    if spent + budget > MAX_BUDGET_TOTAL:
        raise ValueError(
            f"The money of the background sessions would pass {MAX_BUDGET_TOTAL} dollars"
        )
    record = store.submit(workspace, f"{title}: {work}", budget)
    titles[record.id] = title
    _write_list(_started_file(manager, own), titles)
    return record.id


def stop(manager: SessionManager, own: str, task: str, store: Any) -> str:
    """Ask a session this conversation started to stop; any other task is refused."""
    task = session_named(manager, own, task)
    if task not in started_ids(manager, own):
        raise ValueError("This conversation did not start that session")
    record = store.cancel(task)
    return "stopping" if record.cancel_requested else record.status


def _known(store: Any, task: str) -> bool:
    try:
        store.get(task)
    except KeyError:
        return False
    return True


def _write_list(path: Path, titles: Dict[str, str]) -> None:
    from anka.conversation.session import _write_text

    _write_text(path, json.dumps(titles, ensure_ascii=False))


def work_queue() -> Any:
    """The task queue of this computer, as the work command reads it (anka/kernel/store.py)."""
    from anka.kernel.store import TaskStore

    return TaskStore()
