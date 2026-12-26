# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What the agent may do without asking, and what the user has allowed for good."""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlsplit

from anka.execution.checkpoint import sha256
from anka.workspace import atomic_write, config_root

MODES = ("ask", "auto", "plan")
# For these a prefix such as "npm test" says enough about what will happen. Not for "make",
# where every further word is another target.
SUBCOMMAND_TOOLS = {
    "npm": {"test"},
    "pnpm": {"test", "build", "lint"},
    "yarn": {"test", "build", "lint"},
    "cargo": {"bench", "build", "check", "clippy", "doc", "fmt", "test"},
    "go": {"build", "fmt", "test", "vet"},
    "dotnet": {"build", "format", "test"},
}
# "run" starts a script of the project with these, but any program with "uv" or "poetry".
SCRIPT_RUNNERS = {"npm", "pnpm", "yarn"}
SHELL_SYNTAX = re.compile(r"[;&|<>`$\n(){}*?\[\]~!#\\]")


def command_rule(command: str, access: str) -> str:
    """Return what "always allow" would cover: a prefix when safe, else the exact text."""
    command = command.strip()
    if not SHELL_SYNTAX.search(command):
        try:
            words = shlex.split(command)
        except ValueError:
            words = []
        if len(words) > 1 and words[1] in SUBCOMMAND_TOOLS.get(words[0], ()):
            if _only_names(words[2:]):
                return f"{access}:{words[0]} {words[1]} *"
        elif len(words) > 2 and words[1] == "run" and words[0] in SCRIPT_RUNNERS:
            if re.fullmatch(r"\w[\w:.-]*", words[2]) and _only_names(words[3:]):
                return f"{access}:{words[0]} run {words[2]} *"
    return f"{access}:{command}"


def _only_names(words: List[str]) -> bool:
    """Whether these only choose what to work on inside the project.

    Options can name another program to start, such as "go test -exec". What follows "--"
    goes to the script or the tests instead.
    """
    own = words[: words.index("--")] if "--" in words else words
    return not any(
        word.startswith(("-", "/")) or "=" in word or ".." in word.split("/") for word in own
    )


def fetch_rule(url: str) -> str:
    parts = urlsplit(url)
    # On one computer, every port is another program.
    return f"fetch:{parts.hostname or ''}{f':{parts.port}' if parts.port else ''}"


class Permissions:
    """Rules the user granted, per project, stored outside the project.

    A repository must not be able to bring its own permissions along.
    """

    def __init__(self, root_path: Path, path: Optional[Path] = None) -> None:
        self.key = str(root_path.resolve())
        self.path = path or config_root() / "permissions" / f"{sha256(self.key.encode())[:16]}.json"
        self.rules: List[str] = self._load()

    def _load(self) -> List[str]:
        try:
            stored: Dict[str, object] = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        rules = stored.get("rules") if stored.get("project") == self.key else None
        return [str(rule) for rule in rules] if isinstance(rules, list) else []

    def allows(self, rule: str) -> bool:
        """Whether this very rule was granted; ``command_rule`` builds it anew each time."""
        self.rules = self._load()  # Another window may have taken it back.
        return bool(rule) and rule in self.rules

    def grant(self, rule: str) -> None:
        if rule and not self.allows(rule):
            self.rules.append(rule)
            self._save()

    def revoke(self, rule: str) -> None:
        self.rules = [item for item in self._load() if item != rule]
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        document = {"project": self.key, "rules": self.rules}
        atomic_write(self.path, json.dumps(document, indent=2).encode("utf-8"))
