# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What the agent may do without asking, and what the user has allowed for good."""

from __future__ import annotations

import json
import re
import shlex
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple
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


# How long an "always" lasts: forever, or for an hour or a day from the answer, or for this run only.
SPANS = {"": 0, "hour": 3600, "day": 86400, "hours": 4 * 3600, "chat": 0}
# What "for a few hours, every command in the sandbox" keeps: see Toolbox.run_command.
SANDBOX_RULE = "sandbox:write"
# Time never runs back in the record: a clock set back gives no rule a longer life.
SAVE_EVERY = 60.0
# A rule the user chooses to try first is noted for this long before it counts; see try_rule.
TRIAL_SECONDS = 7 * 86400
# The kinds of rule that command_rule, fetch_rule and the other builders make.
KINDS = {
    "read",
    "write",
    "net",
    "full",
    "fetch",
    "mcp",
    "program",
    "format",
    "search",
    "folder",
    "sandbox",
}


def clock() -> float:
    return time.time()


class Permissions:
    """Rules the user granted, per project, stored outside the project.

    A repository must not be able to bring its own permissions along. A rule can end: an hour,
    a day, or with this run of Anka ("chat", never written to the file).
    """

    def __init__(self, root_path: Path, path: Optional[Path] = None) -> None:
        self.key = str(root_path.resolve())
        self.path = path or config_root() / "permissions" / f"{sha256(self.key.encode())[:16]}.json"
        self.rules: List[str] = []
        self.until: Dict[str, float] = {}
        self.seen = 0.0  # The latest time this project's rules were looked at; see _now.
        self.session: List[str] = []
        # New rules for good, on trial until the time given, and what they would have allowed.
        self.trial: Dict[str, float] = {}
        self.shadow: Dict[str, int] = {}
        self._load()

    def _load(self) -> List[str]:
        try:
            stored: Dict[str, object] = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.rules, self.until = [], {}
            return self.rules
        rules = stored.get("rules") if stored.get("project") == self.key else None
        self.rules = [str(rule) for rule in rules] if isinstance(rules, list) else []
        ends = stored.get("until")
        self.until = {}
        if isinstance(ends, dict):
            for rule, when in ends.items():
                # A time that is not a number is no time at all: that rule has ended.
                valid = isinstance(when, (int, float)) and not isinstance(when, bool)
                self.until[str(rule)] = float(when) if valid else 0.0
        self.trial = {}
        trials = stored.get("trial")
        for rule, when in trials.items() if isinstance(trials, dict) else []:
            # As with a time for a timed rule: what is not a time has ended, so it asks again.
            valid = isinstance(when, (int, float)) and not isinstance(when, bool)
            self.trial[str(rule)] = float(when) if valid else 0.0
        self.shadow = {}
        counts = stored.get("shadow")
        for rule, count in counts.items() if isinstance(counts, dict) else []:
            if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
                self.shadow[str(rule)] = count
        seen = stored.get("seen")
        self.seen = (
            float(seen) if isinstance(seen, (int, float)) and not isinstance(seen, bool) else 0.0
        )
        return self.rules

    def _now(self) -> float:
        """The time to judge by: never earlier than the latest one this project has seen."""
        now = clock()
        if now < self.seen:
            return self.seen
        due = now - self.seen >= SAVE_EVERY and self.path.exists()
        self.seen = now
        if due:
            self._save_seen()
        return now

    def _save_seen(self) -> None:
        """Only the time is written here. This object may be older than the rules on disk: another
        console may have taken a rule back since, and that must not be written back."""
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(stored, dict) or stored.get("project") != self.key:
            return
        stored["seen"] = self.seen
        atomic_write(self.path, json.dumps(stored, indent=2).encode("utf-8"))

    def allows(self, rule: str) -> bool:
        """Whether this very rule was granted and has not ended; ``command_rule`` builds it anew."""
        if not rule:
            return False
        if rule in self.session:
            return True
        self._load()  # Another window may have taken it back.
        if rule not in self.rules:
            return False
        ends = self.until.get(rule)
        # A timed yes counts even while the rule is on trial: the user said yes just now.
        if ends is not None and ends > self._now():
            return True
        if rule in self.trial:
            if self._now() < self.trial[rule]:
                # Noted, not allowed: the user sees what the rule would have done.
                self.shadow[rule] = self.shadow.get(rule, 0) + 1
                self._save()
            return False  # On trial, or its trial is over: the user is asked, and a yes counts.
        return ends is None

    def remaining(self, rule: str) -> float:
        """Seconds left for a rule that ends; 0 for one that is forever or gone."""
        ends = self.until.get(rule)
        return max(0.0, ends - self._now()) if ends is not None and self.allows(rule) else 0.0

    def grant(self, rule: str, span: str = "") -> None:
        """Remember a rule: forever (""), for an hour, a day, or until this run of Anka ends.

        A yes counts at once. A rule the user wants tried first goes through try_rule.
        """
        if span not in SPANS:
            raise ValueError(f"unknown span {span!r}")
        if not rule:
            return
        if span == "chat":
            if rule not in self.session:
                self.session.append(rule)
            return
        self._load()
        if span == "":
            self._grant_for_good(rule)
        elif rule in self.rules and rule not in self.until and rule not in self.trial:
            return  # Forever already: a shorter span must not take it back.
        else:
            # Never shorter than a timed grant already kept.
            self.until[rule] = max(self.until.get(rule, 0.0), self._now() + SPANS[span])
        if rule not in self.rules:
            self.rules.append(rule)
        self._save()

    def _grant_for_good(self, rule: str) -> None:
        if rule in self.trial:
            # Still on trial: nothing changes. Once it is over, this yes is what makes it count.
            if self._now() >= self.trial[rule]:
                del self.trial[rule]
                self.shadow.pop(rule, None)
            self.until.pop(rule, None)
            return
        if rule in self.rules and rule not in self.until:
            return  # Already for good.
        self.until.pop(rule, None)

    def for_good(self, rule: str) -> bool:
        return rule in self.rules and rule not in self.until and rule not in self.trial

    def try_rule(self, rule: str) -> None:
        """The user chooses to try a rule for a week first: it is noted, asked about, and counts after a yes."""
        if not rule or rule.partition(":")[0] not in KINDS or ":" not in rule:
            raise ValueError("not a rule Anka knows")
        self._load()
        if rule in self.rules and rule not in self.until and rule not in self.trial:
            raise ValueError("already allowed for good")
        if rule in self.trial:
            return
        self.until.pop(rule, None)
        if rule not in self.rules:
            self.rules.append(rule)
        self.trial[rule] = self._now() + TRIAL_SECONDS
        self.shadow.pop(rule, None)
        self._save()

    def trial_state(self, rule: str) -> Optional[Tuple[int, float]]:
        """While a new rule is on trial: how many steps it would have allowed, and days left."""
        if rule not in self.trial:
            return None
        return self.shadow.get(rule, 0), max(0.0, self.trial[rule] - self._now()) / 86400

    def revoke(self, rule: str) -> None:
        self._load()
        self.rules = [item for item in self.rules if item != rule]
        self.until.pop(rule, None)
        self.trial.pop(rule, None)
        self.shadow.pop(rule, None)
        self.session = [item for item in self.session if item != rule]
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        document: Dict[str, object] = {
            "project": self.key,
            "rules": self.rules,
            "until": {rule: when for rule, when in self.until.items() if rule in self.rules},
            "seen": self.seen,
            "trial": self.trial,
            "shadow": self.shadow,
        }
        atomic_write(self.path, json.dumps(document, indent=2).encode("utf-8"))
