# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""How a project calls Jest, Vitest, or Node's own tests, and how to ask them for more."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import List, Optional, Sequence

JEST, VITEST, NODE = "jest", "vitest", "node --test"
PROGRAMS = {
    "jest": JEST,
    "jest.js": JEST,
    "vitest": VITEST,
    "vitest.mjs": VITEST,
}
# These look at the code, compile it, or clean up; they run no tests.
CHECKS = {"biome", "eslint", "prettier", "rimraf", "tsc", "vue-tsc"}
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")
# Such a script does more than calling programs in a row.
SHELL = re.compile(r"[$`|;<>()\\\n!]|(?<!&)&(?!&)")
# Options whose value is a word of its own.
WITH_VALUE = {
    *("-c", "--config", "-w", "--maxWorkers", "--env", "--environment", "--testTimeout"),
    *("--rootDir", "--root", "-r", "--dir", "--pool", "--project", "--reporter", "--workspace"),
    *("--require", "--import", "--loader", "--experimental-loader", "--env-file", "-C"),
    *("--conditions", "--test-reporter", "--test-reporter-destination", "--test-timeout"),
    *("--test-name-pattern", "--test-concurrency"),
}


@dataclass
class Runner:
    """One call of a test tool, taken apart."""

    tool: str
    # The whole command, to which further options can be added at its end.
    argv: List[str]
    project: Path
    # What comes before the tool, the tool itself, and what follows.
    start: List[str] = field(default_factory=list)
    options: List[str] = field(default_factory=list)
    # Files, folders, or patterns that limit the tests.
    names: List[str] = field(default_factory=list)
    # Whether nothing else belongs to the tests, such as a check of types.
    alone: bool = True
    # The names that stand in quotes, which the shell does not replace by files.
    quoted: List[str] = field(default_factory=list)

    @property
    def can_choose(self) -> bool:
        """Whether single tests can be asked for in its place."""
        return self.tool == NODE or self.names in ([], ["run"][: self.tool == VITEST])

    def measured(self, folder: Path) -> Optional[List[str]]:
        """Return the command that also reports which statements ran; None if there is none."""
        if self.tool == JEST:
            options = [
                "--coverageProvider=babel",
                "--coverageReporters=json",
                f"--coverageDirectory={folder}",
                # How much must be covered is not the question now.
                "--coverageThreshold={}",
            ]
            wanted = ["--coverage", *options]
            keys = ("--coverageProvider", "--coverageDirectory", "--coverageThreshold")
        elif self.tool == VITEST:
            provider = next(
                (
                    name
                    for name in ("istanbul", "v8")
                    if (self.project / f"node_modules/@vitest/coverage-{name}").is_dir()
                ),
                None,
            )
            if provider is None:
                return None
            least = ("lines", "functions", "branches", "statements")
            wanted = [
                "--coverage.enabled",
                f"--coverage.provider={provider}",
                "--coverage.reporter=json",
                f"--coverage.reportsDirectory={folder}",
                "--coverage.thresholds.100=false",
                "--coverage.thresholds.autoUpdate=false",
                *(f"--coverage.thresholds.{name}=0" for name in least),
            ]
            keys = ("--coverage.",)
        else:
            return None
        if any(option.startswith(keys) for option in self.options):
            return None  # Two values for one option are an error.
        separator = ["--"] if self.argv[0] == "npm" else []
        return [*self.argv, *separator, *wanted]


def find_runner(argv: Sequence[str], project: Path) -> Optional[Runner]:
    """Take a test command apart; None if it is anything but one plain call of a known tool."""
    argv = list(argv)
    if argv[:2] != ["npm", "test"]:
        return _call(argv, argv, project)
    try:
        manifest = json.loads((project / "package.json").read_text(encoding="utf-8"))
        scripts = manifest["scripts"]
        script = scripts["test"]
        if not isinstance(script, str) or SHELL.search(script):
            return None
        commands: List[List[str]] = [[]]
        for word in shlex.split(script):
            if word == "&&":
                commands.append([])
            else:
                commands[-1].append(word)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    *checks, call = commands
    if any(not words or PurePosixPath(words[0]).name not in CHECKS for words in checks):
        return None
    runner = _call(call, argv, project)
    if runner is None:
        return None
    around = {"pretest", "posttest"} & set(scripts)
    if any(re.search(r"jest|vitest|\btest", str(scripts[name])) for name in around):
        return None  # Other tests would run unseen.
    runner.alone = not checks and not around
    runner.quoted = [name for name in runner.names if re.search(rf"['\"]{re.escape(name)}", script)]
    return runner


def _call(words: List[str], argv: List[str], project: Path) -> Optional[Runner]:
    place = 0
    while place < len(words) and (
        ASSIGNMENT.match(words[place]) or words[place] in {"cross-env", "npx"}
    ):
        place += 1
    if place == len(words):
        return None
    tool = PROGRAMS.get(PurePosixPath(words[place]).name)
    if PurePosixPath(words[place]).name == "node":
        names: List[str] = []
        options = _options(words[place + 1 :], names)
        if "--test" in options:
            return Runner(NODE, argv, project, words[: place + 1], options, names)
        if not names:
            return None
        place = words.index(names[0], place)
        tool = PROGRAMS.get(PurePosixPath(words[place]).name)
    if tool is None or "--" in words:
        return None
    names = []
    options = _options(words[place + 1 :], names)
    return Runner(tool, argv, project, words[: place + 1], options, names)


def _options(words: Sequence[str], names: List[str]) -> List[str]:
    """Return the options with their values, and add everything else to ``names``."""
    options: List[str] = []
    value = False
    for word in words:
        if value or word.startswith("-"):
            options.append(word)
            value = not value and word in WITH_VALUE
        else:
            names.append(word)
    return options
