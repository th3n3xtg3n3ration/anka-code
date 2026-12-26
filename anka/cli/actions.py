# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Requests in the user's own words: the console runs the command they mean.

The model asks for one of these with ``use_console``; the console carries it out
after the reply has ended, as if the user had typed the command.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

from anka.cli.loop import parse_interval

# Runs at once when the reply has ended.
SHOW = "show"
# Only asks the model, whose steps ask for approval as always.
WORK = "work"
# Asks the user first, with the whole command shown.
ASK = "ask"

MAX_ARGUMENT = 300


@dataclass(frozen=True)
class Action:
    command: str  # The slash command it stands for.
    prefix: str  # Words the command needs before the argument, such as "add ".
    kind: str
    when: str  # What the model reads to choose it; empty when the name says it all.
    takes: bool = False  # Whether the model's argument is passed on at all.


ACTIONS: Dict[str, Action] = {
    "status": Action("/status", "", SHOW, "model and safety settings, not git"),
    "usage": Action("/usage", "", SHOW, "tokens and cost"),
    "desktop": Action("/desktop", "", SHOW, ""),
    "point": Action("/point", "", ASK, "point at page element: selector", True),
    "point_again": Action("/point", "again", SHOW, "again"),
    "context": Action("/context", "", SHOW, ""),
    "diff": Action("/diff", "", SHOW, "uncommitted changes"),
    "programs": Action("/programs", "", SHOW, "still running"),
    "queue_list": Action("/queue", "", SHOW, ""),
    "memory_list": Action("/memory", "", SHOW, "project notes"),
    "skills": Action("/skills", "", SHOW, ""),
    "agents": Action("/agents", "", SHOW, "sub-agents"),
    "config": Action("/config", "", SHOW, ""),
    "help": Action("/help", "", SHOW, "commands"),
    "test": Action("/test", "", SHOW, "run tests"),
    "copy": Action("/copy", "", SHOW, ""),
    "copy_code": Action("/copy", "code", SHOW, "copy the code of the last answer"),
    "plan": Action("/plan", "", WORK, "think a change through, change nothing: request", True),
    "review": Action("/review", "", WORK, "find bugs: branch, focus", True),
    "commit": Action("/commit", "", WORK, "commit changes: hint", True),
    "pr": Action("/pr", "", WORK, "open pull request: hint", True),
    "ci": Action("/ci", "", WORK, "fix failed checks"),
    "comments": Action("/comments", "", WORK, "review comments: number", True),
    "init": Action("/init", "", WORK, "write AGENTS.md"),
    "retry": Action("/retry", "", WORK, "resend last request"),
    "choice": Action("/choices", "", WORK, "change choice: number", True),
    "spec": Action("/spec", "", WORK, "spec: new, run, update", True),
    "spec_check": Action(
        "/spec",
        "check ",
        ASK,
        "test a spec: name",
        True,
    ),
    "compact": Action("/compact", "", WORK, "summarize conversation", True),
    "unsummarize": Action("/unsummarize", "", ASK, "undo the summary"),
    "rename": Action("/rename", "", WORK, "title conversation: title", True),
    "language": Action("/language", "", WORK, "console language: code", True),
    "theme": Action("/theme", "", WORK, "colors: name", True),
    "effort": Action("/effort", "", WORK, "effort: low, medium, high, off", True),
    "export": Action("/export", "", WORK, "save as Markdown"),
    "together": Action("/together", "", SHOW, "bring copies together: names", True),
    "race": Action("/race", "", SHOW, "models race on a task: a,b task", True),
    "undo": Action("/undo", "", ASK, "take back changes"),
    "redo": Action("/redo", "", ASK, "bring back what the last undo took"),
    "rewind": Action("/rewind", "", ASK, "go back to earlier request"),
    "new": Action("/new", "", ASK, "new conversation"),
    "resume": Action("/resume", "", ASK, "continue earlier: session", True),
    "fork": Action("/fork", "", ASK, "copy before request N: number, text", True),
    "side": Action("/side", "", ASK, "ask on the side: question", True),
    "side_back": Action("/side", "back", ASK, "back from the side conversation"),
    "side_drop": Action("/side", "drop", ASK, "drop the side conversation"),
    "ways": Action("/ways", "", SHOW, "compare ways"),
    "keep": Action("/keep", "", ASK, "keep copy"),
    "keep_first": Action("/keep", "first", ASK, ""),
    "loop": Action("/loop", "", ASK, "repeat on timer: 5m request", True),
    "loop_stop": Action("/loop", "stop", ASK, ""),
    "goal": Action("/goal", "", ASK, "work until command passes: cmd -- task", True),
    "work": Action("/work", "", ASK, "run queued tasks: how many", True),
    "queue_add": Action("/queue", "add ", ASK, "queue task: task", True),
    "queue_cancel": Action("/queue", "cancel ", ASK, "number", True),
    "remember": Action("/remember", "", ASK, "note for later: note", True),
    "model": Action("/model", "", ASK, "model: id or free", True),
    "mode_ask": Action("/mode", "ask", ASK, "ask before edits"),
    "mode_plan": Action("/mode", "plan", ASK, ""),
    "mode_auto": Action("/mode", "auto", ASK, "auto edits"),
}

# Asked for nothing when this is the first tool call of a request the user typed.
FREE_FIRST = frozenset({"undo", "new", "mode_plan", "mode_ask", "loop_stop"})


def problem(name: str, argument: str) -> str:
    """Why the model's call cannot run, or nothing."""
    if name not in ACTIONS:
        return f"unknown action {name!r}; choose one of the listed actions"
    if "\n" in argument or "\r" in argument:
        return "the argument must be one line"
    if name == "goal" and not all(part.strip() for part in argument.partition(" -- ")):
        return "goal needs the command that must pass, then the task: pytest -q -- fix the tests"
    if name == "loop":
        interval, _, request = argument.partition(" ")
        try:
            parse_interval(interval)
        except ValueError as exc:
            return f"loop needs the interval, then the request, such as 5m run the tests: {exc}"
        if not request.strip():
            return "loop needs the request after the interval, such as 5m run the tests"
    if name == "choice" and not argument.isdigit():
        return "choice takes the number of a choice, such as 1"
    if name == "point" and len(argument.split()) < 2:
        return "point needs the page and a CSS selector, such as index.html button.save"
    if name == "comments" and argument and not argument.lstrip("#").isdigit():
        return "comments takes only the number of a pull request"  # Never those of strangers.
    if len(argument) > MAX_ARGUMENT:
        return f"the argument is longer than {MAX_ARGUMENT} characters; make it shorter"
    return ""


def passed_on(name: str, argument: str) -> str:
    """The text the command gets, as the user would have typed it after the name."""
    action = ACTIONS[name]
    return f"{action.prefix}{argument if action.takes else ''}".strip()


def describe(name: str, argument: str) -> str:
    """The command as the user sees it, such as "/goal pytest -q"."""
    return " ".join(part for part in (ACTIONS[name].command, passed_on(name, argument)) if part)


def kind_of(name: str) -> Tuple[str, bool]:
    """The class of an action, and whether it may run without a question at once."""
    return ACTIONS[name].kind, name in FREE_FIRST


def description() -> str:
    """What the model reads: each action and when to use it."""
    lines = [f"{name}: {action.when}" if action.when else name for name, action in ACTIONS.items()]
    return "; ".join(lines)
