# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What Anka is doing now, as plain facts: the plan, the steps, helpers and programs.

Nothing here draws or touches a file; activity_view.py shows it.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, NamedTuple, Sequence, Tuple

from anka.agent.mcp import PREFIX
from anka.cli.language import t
from anka.cli.ui.style import printable

MAX_ACTIONS = 30
MAX_OUTPUT_LINES = 200
MAX_PLAN_LINES = 12
SAMPLE_SECONDS = 1.0
STATUSES = ("pending", "in_progress", "done")
# Tools that ask another agent or a helper; they show under Helpers.
BOOKKEEPING_TOOLS = frozenset({"update_plan", "use_console"})
HELPER_TOOLS = frozenset({"ask_agent", "research", "delegate_task", "apply_delegated"})
READ_TOOLS = frozenset(
    {"list_files", "search", "code_map", "read_file", "look_at_page", "use_skill", "fetch_url"}
)
CHANGE_TOOLS = frozenset(
    {"edit_file", "edit_files", "rewrite_code", "write_file", "delete_file", "rename_symbol"}
)
# A runner's own name, or "test" as the task of a build tool; "ls tests/" and "latest" are neither.
TEST_RUN = re.compile(
    r"\b(?:pytest|unittest|tox|nox|jest|vitest|mocha|rspec|ctest|phpunit)\b"
    r"|\b(?:npm|pnpm|yarn|bun|deno|go|cargo|make|just|mix|swift|dotnet|gradlew?|mvnw?)\b"
    r"[^|;&]*\s(?:run\s+)?test\b",
    re.IGNORECASE,
)
# Groups formed from what happens when the model writes no plan.
LOOKING, CHANGING, TESTING, CHECKING = (
    "Looking around",
    "Changing files",
    "Running tests",
    "Checking",
)


@dataclass
class Action:
    """One tool call: what it does, how it ended, and the end of its output."""

    words: str
    started: float
    ended: float = 0.0
    running: bool = True
    failed: bool = False
    declined: bool = False
    detail: str = ""  # Such as "+12 -3" for a change
    output: List[str] = field(default_factory=list)

    def seconds(self, now: float) -> float:
        return (self.ended if not self.running else now) - self.started


@dataclass
class Step:
    """A step of the plan, or a group formed by rule."""

    text: str
    status: str = "pending"
    started: float = 0.0
    ended: float = 0.0
    actions: List[Action] = field(default_factory=list)
    # The last sentence the model said during this step: its claim, never a result.
    told: str = ""
    # Whether the sentence is the title itself, as a step begun by what the model said.
    titled: bool = False


class PlanNote(NamedTuple):
    """One line of the plan as it is printed: "head", "item", "done", "new" or "more"."""

    kind: str
    text: str
    status: str
    seconds: float
    done: int
    total: int


class Activity:
    """The request in progress, what it has done so far, and what runs beside it."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        read_programs: Callable[[], Sequence[Tuple[str, float]]] = lambda: (),
        read_queue: Callable[[], int] = lambda: 0,
    ) -> None:
        self.clock = clock
        # Set by the console: programs still running as (command, started), and queue tasks.
        self.read_programs = read_programs
        self.read_queue = read_queue
        self.programs: List[Tuple[str, float]] = []
        self.queued = 0
        self._sampled = float("-inf")
        self.request = False
        self._told = False
        self.steps: List[Step] = []  # The model's plan
        self.groups: List[Step] = []  # Groups formed by rule, for what has no plan step
        self.helpers: List[Action] = []
        self._open: List[Tuple[str, Action]] = []

    # Turns --------------------------------------------------------------

    def begin_turn(self) -> None:
        self.request = True
        self.steps, self.groups, self.helpers, self._open = [], [], [], []
        self._told = False

    def end_turn(self) -> None:
        """A step the model left open stays open; a group formed by rule is over."""
        self.request = False
        now = self.clock()
        # A sentence with no action after it was only words: it leaves no step.
        self.groups = [group for group in self.groups if not (group.titled and not group.actions)]
        for group in self.groups:
            if group.status != "done":
                group.status, group.ended = "done", now
        self._open = []

    def say(self, text: str) -> None:
        """What the model said between two tool calls. It is a claim: no status changes."""
        sentence = printable(" ".join(text.split()))[:300]
        if not sentence:
            return
        self._told = True
        for step in self.steps:
            if step.status == "in_progress":
                step.told = sentence
                return
        now = self.clock()
        if self.groups and self.groups[-1].status != "done":
            self.groups[-1].status, self.groups[-1].ended = "done", now
        self.groups.append(Step(sentence, "in_progress", now, told=sentence, titled=True))

    def sample(self) -> bool:
        """Ask the console what runs, at most once a second; True when that has changed."""
        now = self.clock()
        if now - self._sampled < SAMPLE_SECONDS:
            return False
        self._sampled = now
        before = (self.programs, self.queued)
        self.programs = list(self.read_programs())
        self.queued = self.read_queue()
        return before != (self.programs, self.queued)

    # Counts -------------------------------------------------------------

    def counts(self) -> Dict[str, int]:
        """What runs now: tasks (the request and queued ones), helpers and programs."""
        return {
            "tasks": int(self.request) + self.queued,
            "helpers": sum(action.running for action in self.helpers),
            "programs": len(self.programs),
        }

    def has_line(self) -> bool:
        """Whether something runs beside the request; the box tells about the request itself."""
        counts = self.counts()
        alone = self.request and counts["tasks"] == 1
        return bool(counts["helpers"] or counts["programs"] or (counts["tasks"] and not alone))

    # The plan -----------------------------------------------------------

    def set_plan(self, steps: Sequence[Dict[str, str]]) -> List[PlanNote]:
        """Take the model's plan; return what to print. A plan with no step in common is new."""
        now = self.clock()
        old = {step.text: step for step in self.steps}
        items = [
            (printable(str(item.get("step", ""))).strip(), _status(item.get("status")))
            for item in steps
            if isinstance(item, dict) and str(item.get("step", "")).strip()
        ]
        fresh = not old or not any(text in old for text, _ in items)
        if fresh:
            old = {}
        notes: List[PlanNote] = []
        new_steps: List[Step] = []
        for text, status in items:
            step = old.get(text) or Step(text)
            if status != step.status:
                if status == "in_progress":
                    step.started = now
                if status == "done":
                    step.ended = now
                    notes.append(("done", step, True))
                step.status = status
            new_steps.append(step)
        for step in new_steps:
            if step.text not in old and step.status != "done":
                notes.append(("new", step, False))
        # A sentence said in the same reply as the plan belongs to the step now in progress.
        said = [group for group in self.groups if group.titled and not group.actions]
        current = next((step for step in new_steps if step.status == "in_progress"), None)
        if said and current is not None and not current.told:
            current.told = said[-1].text
            self.groups = [group for group in self.groups if group not in said]
        done = sum(step.status == "done" for step in new_steps)
        self.steps = new_steps
        if fresh and new_steps:
            head = PlanNote("head", "", "", -1.0, done, len(new_steps))
            rows = [
                PlanNote("item", step.text, step.status, -1.0, done, len(new_steps))
                for step in new_steps
            ]
            rows = rows[:MAX_PLAN_LINES]
            more = len(new_steps) - len(rows)
            if more > 0:
                rows.append(PlanNote("more", str(more), "", -1.0, done, len(new_steps)))
            return [head, *rows]
        result = []
        for _kind, step, finished in notes:
            if finished:
                # -1 means no time is shown: the step has no action.
                seconds = step.ended - step.started if step.actions else -1.0
                result.append(PlanNote("done", step.text, "done", seconds, done, len(new_steps)))
            else:
                result.append(PlanNote("new", step.text, step.status, -1.0, done, len(new_steps)))
        return result

    # Actions ------------------------------------------------------------

    def action_started(self, name: str, args: Dict[str, Any]) -> Action:
        now = self.clock()
        action = Action(words(name, args), now)
        if name in BOOKKEEPING_TOOLS:  # Writing the plan is not work on a step.
            return action
        self._open.append((name, action))
        if name in HELPER_TOOLS:
            self.helpers.append(action)
        else:
            self._step_for(name, args, now).actions.append(action)
        return action

    def action_finished(
        self,
        name: str,
        *,
        failed: bool = False,
        declined: bool = False,
        detail: str = "",
        output: str = "",
    ) -> None:
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index][0] == name:
                action = self._open.pop(index)[1]
                break
        else:
            return
        action.running, action.ended = False, self.clock()
        action.failed, action.declined, action.detail = failed, declined, detail
        action.output = printable(output).splitlines()[-MAX_OUTPUT_LINES:]

    def _step_for(self, name: str, args: Dict[str, Any], now: float) -> Step:
        """The step in progress gets the action; without one, a group formed by rule does."""
        step = self._current_step(name, args, now)
        if len(step.actions) >= MAX_ACTIONS:  # The newest stay.
            del step.actions[0]
        return step

    def _current_step(self, name: str, args: Dict[str, Any], now: float) -> Step:
        for step in self.steps:
            if step.status == "in_progress":
                return step
        group = group_of(name, args)
        last = self.groups[-1] if self.groups else None
        open_last = last is not None and last.status != "done"
        if open_last and (last.titled or (not self._told and last.text == group)):
            step = last
        else:
            if open_last:
                last.status, last.ended = "done", now
            step = Step(group, "in_progress", now)
            self.groups.append(step)
        return step


def _status(value: Any) -> str:
    text = str(value or "pending")
    return text if text in STATUSES else "pending"


def is_test(command: str) -> bool:
    return bool(TEST_RUN.search(command))


def group_of(name: str, args: Dict[str, Any]) -> str:
    if name in CHANGE_TOOLS:
        return CHANGING
    if name == "run_command":
        return TESTING if is_test(str(args.get("command", ""))) else CHECKING
    if name in READ_TOOLS:
        return LOOKING
    return CHECKING


def _object(args: Dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = args.get(key)
        if value:
            return " ".join(printable(str(value)).split())[:120]
    return ""


PROGRAM_WORDS = {
    "read_program": ("Reading program {obj}", "Reading a program"),
    "stop_program": ("Stopping program {obj}", "Stopping a program"),
    "watch_program": ("Watching program {obj}", "Watching a program"),
}


def _say(plain: str, template: str, obj: str) -> str:
    return t(template, obj=obj) if obj else t(plain)


def words(name: str, args: Dict[str, Any]) -> str:
    """A plain sentence with its object, for what a tool is doing; never its raw name."""
    if name.startswith(PREFIX):
        server, _, tool = name[len(PREFIX) :].partition("__")
        return t(
            "Using {server}: {tool}",
            server=printable(server),
            tool=printable(tool.replace("_", " ")),
        )
    if name == "run_command":
        command = _object(args, "command")
        if is_test(command):
            return _say("Running the tests", "Running the tests ({obj})", command)
        return _say("Running a command", "Running a command ({obj})", command)
    if name == "read_file":
        return _say("Reading a file", "Reading {obj}", _object(args, "path"))
    if name in CHANGE_TOOLS:
        if name == "rename_symbol":
            old, new = _object(args, "old"), _object(args, "new")
            if old:
                return t("Renaming {old} to {new}", old=old, new=new)
            return t("Renaming a name")
        if name == "delete_file":
            return _say("Deleting a file", "Deleting {obj}", _object(args, "path"))
        return _say("Changing a file", "Changing {obj}", _object(args, "path"))
    if name == "list_files":
        return _say("Listing the files", "Listing files ({obj})", _object(args, "pattern"))
    if name == "search":
        return _say("Searching the project", 'Searching for "{obj}"', _object(args, "pattern"))
    if name == "code_map":
        return _say("Looking up code", "Looking up {obj}", _object(args, "symbol", "path"))
    if name == "fetch_url":
        return _say("Fetching a page", "Fetching {obj}", _object(args, "url"))
    if name == "web_search":
        return _say("Searching the web", 'Searching the web for "{obj}"', _object(args, "query"))
    if name == "update_plan":
        return t("Updating the plan")
    if name == "ask_user":
        return t("Asking you a question")
    if name == "start_program":
        return _say("Starting a program", "Starting {obj}", _object(args, "command"))
    if name in PROGRAM_WORDS:
        number = _object(args, "number")
        template, plain = PROGRAM_WORDS[name]
        return t(template, obj=number) if number else t(plain)
    if name == "remember":
        return t("Noting something for later")
    if name == "forget":
        return t("Removing a note")
    if name == "research":
        return t("Researching a question")
    if name == "ask_agent":
        return _say("Asking a helper", "Asking the helper {obj}", _object(args, "agent"))
    if name == "delegate_task":
        return t("Starting helpers")
    if name == "apply_delegated":
        return t("Applying a helper's changes")
    if name == "use_skill":
        return _say("Reading a skill", "Reading the skill {obj}", _object(args, "name"))
    if name == "use_console":
        return t("Choosing a console command")
    if name == "look_at_page":
        return _say("Looking at a page", "Looking at {obj}", _object(args, "path"))
    if name == "use_page":
        return t("Working on a page")
    if name == "browse":
        action = str(args.get("action") or "")
        if action == "open":
            return _say("Opening a page", "Opening the page {obj}", _object(args, "url"))
        if action == "click":
            return _say("Clicking", "Clicking item {obj}", _object(args, "number"))
        if action == "type":
            return _say("Typing", "Typing into item {obj}", _object(args, "number"))
        return t("Reading the page")
    return t("Working")
