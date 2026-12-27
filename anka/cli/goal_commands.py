# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Which words of /goal are a check command, so that no model is asked for them.

A check is a test runner's own command, the project's test command, or one that a goal of this
project used before. "make the tests pass" and "test the login page" are aims, not commands.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import List

from anka.workspace import atomic_write, config_root

MAX_REMEMBERED = 20
FILE = "goal-commands.json"
# A runner's command from its first word on, with nothing that chains or substitutes after it.
RUNNER = re.compile(
    r"^(?:python3?\s+-m\s+(?:pytest|unittest)"
    r"|pytest|unittest|tox|nox|jest|vitest|mocha|rspec|ctest|phpunit"
    r"|(?:npm|pnpm|yarn|bun|deno|mix|swift|dotnet|go|cargo|mvn|gradlew?)\s+(?:run\s+)?test"
    r"|(?:make|just)\s+test)"
    r"(?:\s+[^\s;&|`$<>()]+)*\s*$",
    re.IGNORECASE,
)


def is_check(command: str, project_test_command: str = "", remembered: List[str] = ()) -> bool:
    text = " ".join(command.split())
    if not text:
        return False
    if project_test_command and text == " ".join(project_test_command.split()):
        return True
    if text in remembered:
        return True
    return bool(RUNNER.match(text))


def _key(root: Path) -> str:
    return hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def remembered(root: Path) -> List[str]:
    """The check commands that goals of this project used before."""
    found = _load(config_root() / FILE).get(_key(root), [])
    return [item for item in found if isinstance(item, str)] if isinstance(found, list) else []


def remember(root: Path, command: str) -> None:
    """Keep a command that a goal of this project ran, for the next time."""
    text = " ".join(command.split())
    if not text:
        return
    path = config_root() / FILE
    data = _load(path)
    kept = [item for item in remembered(root) if item != text]
    data[_key(root)] = ([text] + kept)[:MAX_REMEMBERED]
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(data, ensure_ascii=False).encode("utf-8"))
