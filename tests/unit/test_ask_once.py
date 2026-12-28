# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One question per plain sentence: a table over every ASK action.

A sentence that asks (anka/cli/actions.py kind ASK) gets at most one yes-or-no question. The
outer "Carry out ...?" counts as one unless the action is in ASKS_OWN, where the command asks
itself. The yes-or-no questions a command asks are counted in its code, and in the helpers it calls.
A command that owns its question must ask it at least once, or nothing would be asked at all.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from anka.cli import actions

SHELL = Path(__file__).resolve().parents[2] / "anka" / "cli" / "shell.py"
YES_NO_ASKS = {"_confirmed", "_yes", "_yes_or_details"}

# Where the static count is higher than what one sentence asks: the question sites are in branches
# a single sentence never takes together, or the second question is a different consent (named).
ALLOWED = {
    "link_setup": "the remove branch of /link asks; a sentence reaches only install",
    "share_off": "/share off shares nothing and asks nothing; the share question is another branch",
    **{
        f"queue_{part}": "the question of /queue commit is another branch"
        for part in ("add", "after", "cancel", "pause", "resume", "skip")
    },
    "keep_first": "/keep first goes to the main folder and ends there; the keep question is another branch",
    "fork": "the copy asks once; a copy without files, or with files changed by hand, asks again: another consent",
    "knowledge_use": "/knowledge use asks once; /knowledge stop is the other branch",
    "knowledge_stop": "/knowledge stop asks once; /knowledge use is the other branch",
    "model": "the argument question and the free-sites question are different branches",
    "model_auto": "the argument question and the free-sites question are different branches",
    "resume_from": "/resume from and deleting a conversation are different branches",
    "setting": "a change with a question of its own asks that; the generic one is the other branch",
    "spec_check": "/spec check asks nothing of its own; the other spec questions belong to other branches",
    "spec_draft": "the draft is written after the outer yes; the question after it checks the text",
    "spec_from": "/spec from asks once, after its files are shown; the other spec questions are other branches",
    "stages": "the run question, and the question before a written plan replaces STAGES.md: another consent",
    "undo": "undo outside the project, plain undo and numbered undo are different branches",
    "undo_number": "numbered undo asks once; the other undo questions are other branches",
    "watch": "a command watch asks its own question; other watches ask the generic one: different branches",
    "watch_do": "a command watch asks its own question; other watches ask the generic one: different branches",
    "watch_stop": "stopping a watch asks the generic one; the watch question is another branch",
    "goal": "/goal asks once, after its proof is shown",
    "delete_chat": "deleting a conversation asks once; /resume from is another branch of the same handler",
    "resume": "/resume asks only for the conversation to open; the yes questions are other branches",
}


def _module():
    return ast.parse(SHELL.read_text(encoding="utf-8"))


def _functions(tree):
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.setdefault(node.name, node)
    return found


def _calls(node):
    for item in ast.walk(node):
        if isinstance(item, ast.Call):
            func = item.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            yield name, item


def _is_yes_no(call: ast.Call) -> bool:
    values = {
        n.value for n in ast.walk(call) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }
    return "yes" in values and bool(values & {"", "no"})


def _questions(functions, name: str, depth: int = 2, any_choice: bool = False) -> int:
    node = functions.get(name)
    if node is None:
        return 0
    count = 0
    for called, call in _calls(node):
        if called in YES_NO_ASKS or (called == "choose_async" and (any_choice or _is_yes_no(call))):
            count += 1
        elif depth and called in functions and called != name:
            count += _questions(functions, called, depth - 1, any_choice)
    return count


ASK_ACTIONS = sorted(name for name, action in actions.ACTIONS.items() if action.kind == actions.ASK)


@pytest.mark.parametrize("name", ASK_ACTIONS)
def test_a_plain_sentence_asks_at_most_one_yes_or_no(name):
    if name in ALLOWED:
        assert ALLOWED[name]  # Every exception says why.
        return
    functions = _functions(_module())
    action = actions.ACTIONS[name]
    handler = "_command_" + action.command[1:].replace("-", "_")
    outer = 0 if name in actions.ASKS_OWN else 1
    inner = _questions(functions, handler)
    assert outer + inner <= 1, f"{name} ({action.command}) asks {outer + inner} yes-or-no questions"


@pytest.mark.parametrize("name", sorted(actions.ASKS_OWN))
def test_a_command_that_owns_its_question_asks_it(name):
    functions = _functions(_module())
    action = actions.ACTIONS[name]
    handler = "_command_" + action.command[1:].replace("-", "_")
    asked = _questions(functions, handler, any_choice=True)
    assert asked >= 1, f"{name} would run without any question"
