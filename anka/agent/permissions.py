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
# For these a prefix such as "npm run" says enough about what will happen.
SUBCOMMAND_TOOLS = {
    "npm",
    "pnpm",
    "yarn",
    "uv",
    "cargo",
    "go",
    "make",
    "poetry",
    "bundle",
    "dotnet",
}
# Their arguments decide what code runs or what leaves the machine.
WIDE_SUBCOMMANDS = {
    "add",
    "ci",
    "create",
    "dlx",
    "exec",
    "get",
    "i",
    "init",
    "install",
    "publish",
    "push",
    "run",
    "tool",
    "tools",
    "x",
}
SHELL_SYNTAX = re.compile(r"[;&|<>`$\n(){}*?\[\]~!#\\]")


def command_rule(command: str, access: str) -> str:
    """Return what "always allow" would cover: a prefix when safe, else the exact text."""
    command = command.strip()
    if not SHELL_SYNTAX.search(command):
        try:
            words = shlex.split(command)
        except ValueError:
            words = []
        if len(words) > 1 and words[0] in SUBCOMMAND_TOOLS and re.fullmatch(r"[\w:.-]+", words[1]):
            if not words[1].startswith("-") and words[1] not in WIDE_SUBCOMMANDS:
                return f"{access}:{words[0]} {words[1]} *"
            if words[1] == "run" and len(words) > 2 and re.fullmatch(r"[\w:.-]+", words[2]):
                return f"{access}:{words[0]} run {words[2]} *"
    return f"{access}:{command}"


def fetch_rule(url: str) -> str:
    return f"fetch:{urlsplit(url).hostname or ''}"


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
        return bool(rule) and rule in self.rules

    def grant(self, rule: str) -> None:
        if rule and rule not in self.rules:
            self.rules.append(rule)
            self._save()

    def revoke(self, rule: str) -> None:
        self.rules = [item for item in self.rules if item != rule]
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        document = {"project": self.key, "rules": self.rules}
        atomic_write(self.path, json.dumps(document, indent=2).encode("utf-8"))
