# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A helper moved to another computer: one file with its agent file, notes, goal and open tasks.

Export writes the file; import reads it back, checks every part as data, shows what it holds,
and only then keeps it. Nothing in the file runs, and a key or a password in it stops the export
or the import. The file never replaces a file that exists, and a half-written file is never left.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from anka.agent import specialists
from anka.agent.helpers import (
    MAX_NOTES,
    MAX_TASKS,
    HelperError,
    HelperStore,
    checked_goal,
    checked_note,
    checked_task,
)
from anka.agent.notes import looks_secret
from anka.agent.specialists import Specialist, find_specialists
from anka.workspace import config_root

FORMAT = "anka-helper"
VERSION = 1
MAX_BUNDLE_BYTES = 1_000_000
MAX_AGENT_BYTES = 400_000

# Texts for the person: the console and the command line translate them.
NOT_A_BUNDLE = "This file is not a helper moved by Anka"
BAD_BUNDLE = "This file cannot be read as a helper: {why}"
TOO_BIG = "The file is larger than {limit} bytes"
PLUGIN_HELPER = "A helper that comes from a plugin cannot be moved; only your own helpers can"
AGENT_TOO_BIG = "The helper's file is larger than {limit} bytes"
SECRET_LINE = "The helper's file has a line that looks like a password or a key. Remove it first"
ALREADY_THERE = "A file of that name is already there: {path}"
NOT_A_FILE = "The file is not a plain file that can be read"
NO_HELPER = "There is no helper named {name}"


@dataclass
class Bundle:
    """A helper as it is read from a file: its agent text and what it kept, all checked."""

    name: str
    agent: str
    goal: Optional[str] = None
    notes: List[str] = field(default_factory=list)
    tasks: List[str] = field(default_factory=list)


def _parsed(text: str) -> Optional[Specialist]:
    """The agent text read as the agent loader reads a file; None when it is not usable."""
    with tempfile.TemporaryDirectory(prefix="anka-helper-bundle-") as folder:
        path = Path(folder) / "agent.md"
        path.write_text(text, encoding="utf-8")
        return specialists._load(path, with_model=False)


def export_text(root_path: Path, name: str) -> str:
    """The file that carries one of the user's helpers; HelperError when it cannot be moved."""
    found = find_specialists(root_path).get(name.strip().lower())
    if found is None:
        raise HelperError(NO_HELPER, name=name)
    if ":" in found.name:
        raise HelperError(PLUGIN_HELPER)
    agent = _agent_text(found)
    store = HelperStore(root_path, found.name)
    goal = store.goal()
    document = {
        "format": FORMAT,
        "version": VERSION,
        "name": found.name,
        "agent": agent,
        "goal": goal["text"] if goal else None,
        "notes": store.notes(),
        "tasks": [task["text"] for task in store.tasks() if task["state"] == "open"],
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def _agent_text(found: Specialist) -> str:
    try:
        text = found.path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise HelperError(BAD_BUNDLE, why=str(exc)) from exc
    if len(text.encode("utf-8")) > MAX_AGENT_BYTES:
        raise HelperError(AGENT_TOO_BIG, limit=MAX_AGENT_BYTES)
    if any(looks_secret(line) for line in text.splitlines()):
        raise HelperError(SECRET_LINE)
    return text


def read_bundle(text: str) -> Bundle:
    """Check a file's text as a helper; every part must pass, or nothing is taken in."""
    if len(text.encode("utf-8")) > MAX_BUNDLE_BYTES:
        raise HelperError(TOO_BIG, limit=MAX_BUNDLE_BYTES)
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise HelperError(BAD_BUNDLE, why="not JSON") from exc
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise HelperError(NOT_A_BUNDLE)
    if document.get("version") != VERSION:
        raise HelperError(BAD_BUNDLE, why="another version")
    agent = document.get("agent")
    if not isinstance(agent, str) or not agent.strip():
        raise HelperError(BAD_BUNDLE, why="no agent file")
    if len(agent.encode("utf-8")) > MAX_AGENT_BYTES:
        raise HelperError(AGENT_TOO_BIG, limit=MAX_AGENT_BYTES)
    if any(looks_secret(line) for line in agent.splitlines()):
        raise HelperError(SECRET_LINE)
    found = _parsed(agent)
    if found is None:
        raise HelperError(BAD_BUNDLE, why="the agent file has no usable name and description")
    goal = document.get("goal")
    goal = checked_goal(goal) if goal is not None else None
    notes = _list_of(document, "notes", MAX_NOTES)
    checked_notes: List[str] = []
    for item in notes:
        checked_notes.append(checked_note(item, checked_notes))
    tasks = [checked_task(item) for item in _list_of(document, "tasks", MAX_TASKS)]
    return Bundle(found.name, agent, goal, checked_notes, tasks)


def _list_of(document: dict, key: str, limit: int) -> List[str]:
    items = document.get(key) or []
    if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
        raise HelperError(BAD_BUNDLE, why=f"{key} is not a list of texts")
    if len(items) > limit:
        raise HelperError(BAD_BUNDLE, why=f"{key} has more than {limit} items")
    return items


def free_name(folder: Path, name: str) -> str:
    """The name, or the name with a number, that no file of the folder has."""
    unique, number = name, 2
    while (folder / f"{unique}.md").exists():
        unique, number = f"{name}-{number}", number + 1
    return unique


def place_new(folder: Path, name: str, text: str) -> Path:
    """A helper's file in a folder, under its name; see write_new."""
    return write_new(folder / f"{name}.md", text)


def write_new(path: Path, text: str) -> Path:
    """Write a new file that never replaces one: written beside, then linked in one step, so a
    file cut off in the middle is never left under the name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.anka-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        try:
            os.link(temp_name, path)  # Fails when the name is taken: nothing is replaced.
        except FileExistsError as exc:
            raise HelperError(ALREADY_THERE, path=str(path)) from exc
    finally:
        os.unlink(temp_name)
    return path


def install(root_path: Path, bundle: Bundle) -> Tuple[str, Path]:
    """Keep the helper: its file in the user's folder, its notes and tasks for this project.

    Nothing is kept when a part fails; the file is taken back when the notes cannot be written.
    """
    folder = config_root() / "agents"
    unique = free_name(folder, bundle.name)
    store = HelperStore(root_path, unique)
    text = bundle.agent
    if unique != bundle.name:
        text = text.replace(f"name: {bundle.name}\n", f"name: {unique}\n", 1)
    path = place_new(folder, unique, text)
    try:
        store.restore(bundle.notes, bundle.tasks, bundle.goal)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return unique, path
