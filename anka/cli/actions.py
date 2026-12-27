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
    # Another action covers it with an argument, so only the short question to small models
    # names it: the tool goes along with every request, and each name in it costs.
    small_only: bool = False


ACTIONS: Dict[str, Action] = {
    "status": Action("/status", "", SHOW, "model, safety"),
    "usage": Action("/usage", "", SHOW, "tokens and cost"),
    "desktop": Action("/desktop", "", SHOW, ""),
    "point": Action("/point", "", ASK, "page element: selector, again", True),
    "point_again": Action("/point", "again", SHOW, "", small_only=True),
    "context": Action("/context", "", SHOW, ""),
    "diff": Action("/diff", "", SHOW, "uncommitted changes"),
    "scan": Action(
        "/scan",
        "",
        WORK,
        "scan the whole project for security problems; no-model: rules only",
        True,
    ),
    "merge_pr": Action("/merge", "", WORK, "merge a pull request: number, method", True),
    "review_guide": Action(
        "/guide", "", SHOW, "changed files in reading order; mark FILE: seen", True
    ),
    "programs": Action("/programs", "", SHOW, "still running"),
    "queue_list": Action("/queue", "", SHOW, ""),
    "memory_list": Action("/memory", "", SHOW, "project notes"),
    "all": Action("/all", "", SHOW, "all projects"),
    "memory_check": Action("/memory", "check", SHOW, "old notes"),
    "skills": Action("/skills", "", SHOW, ""),
    "agents": Action("/agents", "", SHOW, "sub-agents", True),
    "config": Action("/config", "", SHOW, ""),
    "help": Action("/help", "", SHOW, "commands"),
    "test": Action("/test", "", SHOW, "run tests"),
    "copy": Action("/copy", "", SHOW, "answer; or: code", True),
    "copy_code": Action("/copy", "code", SHOW, "", small_only=True),
    "activity": Action("/activity", "", SHOW, "what you do now"),
    "plan": Action("/plan", "", WORK, "think, change nothing: request", True),
    "review": Action("/review", "", WORK, "find bugs: branch, focus", True),
    "commit": Action("/commit", "", WORK, "commit changes: hint", True),
    "pr": Action("/pr", "", WORK, "open pull request: hint", True),
    # Asks by itself, whoever starts it; so does the look at the packages.
    "follow": Action("/pr", "follow ", SHOW, "repair PR until merged: number, stop", True),
    "packages": Action("/packages", "", SHOW, "unsafe packages"),
    # These three ask by themselves as well.
    "always": Action(
        "/always",
        "add ",
        SHOW,
        "at 09:00 mon-fri x; every 2h x",
        True,
    ),
    "always_list": Action("/always", "", SHOW, "", small_only=True),
    "mcp_add": Action("/mcp", "add ", SHOW, "command or address", True),
    "skill_new": Action("/skill", "new ", WORK, "about", True),
    "pin": Action("/pin", "", SHOW, ""),
    "ci": Action("/ci", "", WORK, "fix failed checks"),
    "comments": Action("/comments", "", WORK, "review comments: number", True),
    "init": Action("/init", "", WORK, "write AGENTS.md"),
    "retry": Action("/retry", "", WORK, "resend last request"),
    "choice": Action("/choices", "", WORK, "change choice: number", True),
    "away": Action(
        "/away",
        "",
        SHOW,
        "news: 3h, yesterday",
        True,
    ),
    "spec": Action("/spec", "", WORK, "spec: new, run, update", True),
    "spec_check": Action(
        "/spec",
        "check ",
        ASK,
        "test a spec: name",
        True,
    ),
    "compact": Action("/compact", "", WORK, "summarize", True),
    "unsummarize": Action("/unsummarize", "", ASK, ""),
    "rename": Action("/rename", "", WORK, "title", True),
    "language": Action("/language", "", WORK, "console language: code", True),
    "style": Action("/style", "", WORK, "answers: short, explain, teach, off", True),
    "shortcuts": Action("/keys", "", SHOW, ""),
    "statusline": Action("/statusline", "", SHOW, ""),
    "theme": Action("/theme", "", WORK, "colors or look: name", True),
    "effort": Action("/effort", "", WORK, "effort: low, medium, high, off", True),
    "export": Action("/export", "", WORK, "save as Markdown"),
    "together": Action("/together", "", SHOW, "copies: names", True),
    "race": Action("/race", "", SHOW, "models: a,b task", True),
    "undo": Action("/undo", "", ASK, "take back changes"),
    "undo_number": Action("/undo", "", ASK, "one earlier request: number", True),
    "redo": Action("/redo", "", ASK, "undo the undo"),
    "rewind": Action("/rewind", "", ASK, "earlier request"),
    "why": Action("/why", "", SHOW, "who wrote lines: file:12-20", True),
    "side": Action("/side", "", ASK, "ask aside: question, back, drop", True),
    "side_back": Action("/side", "back", ASK, "", small_only=True),
    "side_drop": Action("/side", "drop", ASK, "", small_only=True),
    "new": Action("/new", "", ASK, "new conversation"),
    "private": Action("/new", "private", ASK, "not kept"),
    "delete_chat": Action("/resume", "delete ", ASK, "words", True),
    "resume": Action("/resume", "", ASK, "earlier chat", True),
    "resume_from": Action("/resume", "from ", ASK, "claude or codex", True),
    "fork": Action("/fork", "", ASK, "copy before request: number, text", True),
    "ways": Action("/ways", "", SHOW, ""),
    "keep": Action("/keep", "", ASK, "keep copy"),
    "keep_first": Action("/keep", "first", ASK, ""),
    "loop": Action("/loop", "", ASK, "repeat on timer: 5m request", True),
    "loop_stop": Action("/loop", "stop", ASK, ""),
    "watch": Action("/when", "", ASK, "on news: checks, pr 12, file x -> request", True),
    "watch_do": Action("/when", "", ASK, "", True, small_only=True),
    "watch_stop": Action("/when", "stop", ASK, "", small_only=True),
    "goal": Action("/goal", "", ASK, "work until a command passes: cmd -- task, or an aim", True),
    "recipe": Action("/recipe", "", ASK, "", True),
    "recipe_new": Action("/recipe", "new ", ASK, "", True, small_only=True),
    "recipe_go_on": Action("/recipe", "continue", ASK, "", small_only=True),
    "parts": Action("/parts", "", ASK, "do goal in parallel parts: goal", True),
    "hooks": Action("/hooks", "", ASK, "list; off done; new what", True),
    "hook_new": Action("/hooks", "new ", ASK, "", True, small_only=True),
    "backup": Action("/backup", "", ASK, "Anka's settings, chats"),
    "log": Action("/log", "", SHOW, "Anka's errors"),
    "outdated": Action(
        "/config", "outdated", SHOW, "saved settings with an old default", small_only=True
    ),
    "models": Action("/models", "", SHOW, "models you can choose", small_only=True),
    "kiro_import": Action(
        "/import", "kiro", ASK, "take over Kiro settings and agents", small_only=True
    ),
    "feedback": Action(
        "/feedback", "", ASK, "send feedback to the maker: words", True, small_only=True
    ),
    "changes": Action(
        "/changes", "", SHOW, "what changed in a release: version", True, small_only=True
    ),
    "bug_report": Action("/bugreport", "", SHOW, "report for a bug", small_only=True),
    "record": Action("/record", "", SHOW, "what was allowed or refused here"),
    "helper": Action("/helper", "", ASK, "name, task", True),
    "helper_new": Action("/helper", "new ", ASK, "", True, small_only=True),
    "helper_all": Action("/helper", "all ", ASK, "", True, small_only=True),
    "helper_show": Action("/helper", "", SHOW, "", True, small_only=True),
    "find": Action("/find", "", SHOW, "words in this chat", True),
    "setting": Action("/config", "", ASK, "change: key value", True),
    # Asks by itself, whoever starts it.
    "logout": Action("/logout", "", SHOW, "forget key: provider", True),
    "work": Action("/work", "", ASK, "run queued tasks: how many", True),
    "queue_add": Action("/queue", "add ", ASK, "task", True),
    "queue_cancel": Action("/queue", "cancel ", ASK, "number", True),
    "queue_pause": Action("/queue", "pause ", ASK, "number", True),
    "ask_me": Action(
        "/ask-me", "", ASK, "ask one question at a time until the task is clear", True
    ),
    "spec_from": Action("/spec", "from ", ASK, "a whole spec from one sentence", True),
    "queue_resume": Action("/queue", "resume ", ASK, "number", True),
    "remember": Action("/remember", "", ASK, "note", True),
    "model": Action("/model", "", ASK, "model: id or free", True),
    "mode_ask": Action("/mode", "ask", ASK, "ask before edits"),
    "mode_plan": Action("/mode", "plan", ASK, ""),
    "mode_auto": Action("/mode", "auto", ASK, "auto edits"),
    # Plain sentences only (anka/cli/plain_words.py): none of these is named to the model.
    "sources_add": Action("/sources", "add ", SHOW, "", True, small_only=True),
    "sources_find": Action("/sources", "find ", SHOW, "", True, small_only=True),
    "sources_list": Action("/sources", "", SHOW, "", small_only=True),
    "memory_about": Action("/memory", "about", SHOW, "", small_only=True),
    # Asks which note when the words do not name one; it removes only what the user chose.
    "memory_forget": Action("/forget", "", SHOW, "", True, small_only=True),
    "remember_all": Action("/memory", "personal ", ASK, "", True, small_only=True),
    "rule": Action("/rule", "", SHOW, "", True, small_only=True),
    "skill_add": Action("/skill", "add ", SHOW, "", True, small_only=True),
    "overview": Action("/overview", "", SHOW, "", small_only=True),
    "guidance_add": Action("/guidance", "add ", SHOW, "", True, small_only=True),
}

# Asked for nothing when this is the first tool call of a request the user typed.
FREE_FIRST = frozenset({"undo", "new", "mode_plan", "mode_ask", "loop_stop"})

# The tool names these, in the order above, and every other action through OTHER: the tool's text
# must not grow with the actions. Named: all of FREE_FIRST, and the ones a person most often
# starts in the middle of a conversation (the examples of the console's note, and the everyday
# checks, commits and questions about running work). Any action is still accepted by its name.
SHORT = (
    "status",
    "usage",
    "diff",
    "scan",
    "merge_pr",
    "review_guide",
    "programs",
    "queue_list",
    "test",
    "plan",
    "review",
    "commit",
    "pr",
    "follow",
    "always",
    "ci",
    "comments",
    "retry",
    "away",
    "compact",
    "undo",
    "redo",
    "why",
    "new",
    "loop",
    "loop_stop",
    "goal",
    "watch",
    "mode_ask",
    "mode_plan",
)
# The name the tool takes for an action it does not name: the argument then says what is wanted.
OTHER = "other"


def problem(name: str, argument: str) -> str:
    """Why the model's call cannot run, or nothing."""
    if name not in ACTIONS:
        return f"unknown action {name!r}; choose one of the listed actions"
    if "\n" in argument or "\r" in argument:
        return "the argument must be one line"
    if name == "goal":  # Words without " -- " are an aim; a separator needs its command first.
        padded = f" {argument.strip()} "
        if not argument.strip() or (" -- " in padded and not padded.partition(" -- ")[0].strip()):
            return "goal needs what must be true, such as the tests pass, or: pytest -q -- fix them"
    if name == "loop":
        interval, _, request = argument.partition(" ")
        try:
            parse_interval(interval)
        except ValueError as exc:
            return f"loop needs the interval, then the request, such as 5m run the tests: {exc}"
        if not request.strip():
            return "loop needs the request after the interval, such as 5m run the tests"
    if name in ("watch", "watch_do") and argument != "stop":
        kind = argument.split()[0] if argument else ""
        if kind not in ("checks", "pr", "file", "command"):
            return "watch takes checks, pr 12, file <path> or command <command>, then -> request"
    if name == "choice" and not argument.isdigit():
        return "choice takes the number of a choice, such as 1"
    if name in ("find", "logout", "helper_new", "always", "mcp_add") and not argument:
        return f"{name} needs its words"
    if name == "setting" and len(argument.split()) < 2:
        return "setting needs the key and its new value, such as budget.max_usd_per_task 2"
    if name == "copy" and argument not in ("", "code") and not argument.isdigit():
        return "copy takes nothing, code, or how many answers back"
    if name == "point" and argument != "again" and len(argument.split()) < 2:
        return "point needs the page and a CSS selector, such as index.html button.save"
    if name == "follow" and argument not in ("", "stop") and not argument.isdigit():
        return "follow takes the number of a pull request, or stop"
    if name == "undo_number" and not argument.isdigit():
        return "undo_number takes the number of a request, 1 for the latest"
    if name == "resume_from" and argument not in ("claude", "codex"):
        return "resume_from takes claude or codex"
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


def offered() -> Dict[str, Action]:
    """The actions the tool names; see SHORT."""
    return {name: ACTIONS[name] for name in SHORT}


def description() -> str:
    """What the model reads: each named action and when to use it, then how to reach the others."""
    # A name that says it all is not repeated here: the list of allowed values has it.
    hints = "; ".join(f"{name}: {ACTIONS[name].when}" for name in SHORT if ACTIONS[name].when)
    return (
        f"{hints}. {OTHER}: any other console action; its argument says in plain words what "
        "the user wants, as they said it"
    )
