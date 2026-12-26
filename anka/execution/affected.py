# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Which tests a change concerns, and how to run only those.

They can only show that a change is wrong. That it is right takes the whole suite.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path, PurePosixPath
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union

from anka.execution.isolation import CommandResult
from anka.execution.script_runner import find_runner
from anka.execution.script_tests import RUNNABLE, ScriptRun, ScriptTests
from anka.execution.workspace_copy import workspace_files

PYTEST = "pytest"
GO = "go test ./..."
NPM = "npm test"
# Running some tests twice only pays off when all of them take long.
SLOW_SECONDS = 10.0
# As long as nobody knows how long they take, their number has to do.
MANY_TESTS = 50
MAX_SECONDS = 60.0
MAX_SECONDS_UNKNOWN = 30.0
MAX_TARGETS = 40
MAX_DEPTH = 3
MAX_FOLLOWED = 100
# Leaves files out while pytest looks for tests. Naming the files on the command line instead
# would also run those that the project's settings exclude. What failed is noted, because the
# exit code may as well mean that too few tests ran for the required coverage.
PLUGIN = """\
import json, os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "files.json"), encoding="utf-8") as source:
    WANTED = set(json.load(source))


def left_out(path):
    if os.path.isdir(path) or os.path.basename(path) in ("conftest.py", "__init__.py"):
        return None
    return None if os.path.realpath(path) in WANTED else True


if int(pytest.__version__.split(".")[0]) >= 7:

    @pytest.hookimpl(tryfirst=True)
    def pytest_ignore_collect(collection_path):
        return left_out(str(collection_path))

else:

    @pytest.hookimpl(tryfirst=True)
    def pytest_ignore_collect(path):
        return left_out(str(path))


def note(report):
    if report.failed:
        with open(os.path.join(HERE, "failed"), "a", encoding="utf-8") as target:
            target.write(ascii(report.nodeid) + "\\n")


def pytest_runtest_logreport(report):
    note(report)


def pytest_collectreport(report):
    note(report)
"""
GO_FAILED = re.compile(r"^FAIL\t\S+(?:\t[\d.]+s| \[build failed\])", re.MULTILINE)
GO_PATH = re.compile(r"[\w.~+/-]+", re.ASCII)


def seconds_allowed(known: Optional[float], tests: int, timeout_seconds: float) -> float:
    """Return how long affected tests may take in advance; 0 when they should not run."""
    if known is None:
        return min(MAX_SECONDS_UNKNOWN, timeout_seconds) if tests >= MANY_TESTS else 0.0
    return min(MAX_SECONDS, known / 2, timeout_seconds) if known >= SLOW_SECONDS else 0.0


class ProjectTests:
    """The tests of a project with a change, found without copying it."""

    def __init__(self, root: Path, changed: Dict[str, Optional[bytes]], in_place: Iterable[str]):
        """``changed`` has new content (None: deleted); ``in_place`` was changed on disk already."""
        self.root = root
        self.contents = changed
        self.changed = [*changed, *(path for path in in_place if path not in changed)]
        names = {path.as_posix() for path in workspace_files(root)} | set(changed)
        self.files = sorted(name for name in names if changed.get(name, b"") is not None)
        self.all = {PYTEST: self._python_tests(), GO: self._go_packages(), NPM: set()}
        self.scripts = self._script_tests()
        if self.scripts is not None:
            self.all[NPM] = self.scripts.all

    def affected(self, label: str, all_of_them: bool = False) -> List[str]:
        """Return test files or Go packages that the change concerns; none if too many.

        ``all_of_them``: none either if some that it concerns may be missing.
        """
        tests = self.all[label]
        limit = min(MAX_TARGETS, len(tests) // 2)
        if label == NPM:
            changed = [path for path in self.changed if path.endswith(RUNNABLE)]
            if self.scripts is None or not changed:
                return []
            if any(self.contents.get(path, b"") is None for path in changed):
                return []  # The tools do not know who used a deleted file.
            reached = self.scripts.reached(changed, all_of_them)
            return sorted(reached) if len(reached) <= limit else []
        if label == GO and all_of_them:
            return []  # Nobody looks for the packages that import these.
        if label == GO:
            packages = {_package(path) for path in self.changed if path.endswith(".go")}
            found = sorted(packages & tests)
            return found if len(found) <= limit else []
        return self._importing(tests, limit, all_of_them)

    def run(
        self, label: str, targets: Sequence[str], project: Path, folder: Path, all_of_them: bool
    ) -> Union[AffectedRun, ScriptRun]:
        """Prepare a run of these tests in a copy of the project."""
        if label != NPM or self.scripts is None:
            return AffectedRun(label, targets, project, folder)
        changed = [path for path in self.changed if path.endswith(RUNNABLE)]
        return ScriptRun(self.scripts.runner, changed, targets, project, folder, all_of_them)

    def _importing(self, tests: Set[str], limit: int, all_of_them: bool) -> List[str]:
        """Follow the imports from the changed files, the nearest tests first."""
        from anka.agent.usages import import_lines, users_among  # It imports the validator.

        level = [path for path in self.changed if path.endswith(".py")]
        found = [path for path in level if path in tests]
        if not level or len(found) > limit:
            return []
        lines = import_lines(self.files, self.root, self.contents)
        if all_of_them:
            reached: Set[str] = set()
            for path in level:
                users = _all_users(path, lines)
                if users is None or not users & tests:
                    return []  # Something else must use it, in a way that is not visible.
                reached |= users & tests
            return sorted(reached) if len(reached) <= limit else []
        seen = set(level)
        for _ in range(MAX_DEPTH):
            if len(seen) > MAX_FOLLOWED:
                break
            users = {user for path in level for user in users_among(path, lines)}
            level = sorted(users - seen)
            nearest = [path for path in level if path in tests]
            if not level or len(found) + len(nearest) > limit:
                break
            seen.update(level)
            found += nearest
        return sorted(found)

    def _python_tests(self) -> Set[str]:
        return {
            path
            for path in self.files
            if path.endswith(".py")
            and (PurePosixPath(path).name.startswith("test_") or path.endswith("_test.py"))
            and (path in self.contents or (self.root / path).is_file())
        }

    def _script_tests(self) -> Optional[ScriptTests]:
        """Return the tests of Jest, Vitest, or Node if "npm test" only calls one of them."""
        if "package.json" in self.changed:
            return None
        runner = find_runner(["npm", "test"], self.root)
        if runner is None or not runner.can_choose:
            return None
        return ScriptTests(self.root, self.files, self.contents, runner)

    def _go_packages(self) -> Set[str]:
        """Return the packages with tests that "./..." covers."""
        others = {
            str(PurePosixPath(path).parent)
            for path in self.files
            if path.endswith("/go.mod")  # A module of its own.
        }
        found = set()
        for path in self.files:
            folder = PurePosixPath(path).parent
            if (
                path.endswith("_test.go")
                and not any(
                    part in {"testdata", "vendor"} or part.startswith(("_", "."))
                    for part in folder.parts
                )
                and not others.intersection(map(str, (folder, *folder.parents)))
                and GO_PATH.fullmatch(str(folder))
            ):
                found.add(_package(path))
        return found


class AffectedRun:
    """One run of only these test files or packages."""

    def __init__(self, label: str, targets: Sequence[str], project: Path, folder: Path) -> None:
        self.targets = [item for item in targets if (project / item).exists()]
        self.python = label == PYTEST
        self.folder = folder
        kind = "test file" if self.python else "package"
        plural = "" if len(self.targets) == 1 else "s"
        tool = PYTEST if self.python else "go test"
        self.label = f"{tool} on {len(self.targets)} affected {kind}{plural}"
        if self.python:
            folder.mkdir()
            files = [os.path.realpath(project / item) for item in self.targets]
            (folder / "files.json").write_text(json.dumps(files), encoding="utf-8")
            (folder / "anka_affected.py").write_text(PLUGIN, encoding="utf-8")

    def command(self, argv: List[str], env: Dict[str, str]) -> Tuple[List[str], Dict[str, str]]:
        if not self.python:
            return [*argv[:-1], *self.targets], env
        paths = os.pathsep.join([env["PYTHONPATH"], str(self.folder)])
        return [*argv, "-p", "anka_affected"], {**env, "PYTHONPATH": paths}

    def failed(self, result: CommandResult) -> Optional[bool]:
        """Return whether tests failed; None when something else went wrong."""
        if result.timed_out:
            return None
        if self.python:
            if (self.folder / "failed").exists():
                return True
            # 1: not enough coverage, for example. 5: no tests in these files.
            return False if result.returncode in {0, 1, 5} else None
        if result.returncode == 0:
            return False
        return True if GO_FAILED.search(result.output) else None


def _all_users(path: str, lines: Mapping[str, str]) -> Optional[Set[str]]:
    """Return the file with all that import it, also through others; None if too many."""
    from anka.agent.usages import users_among

    seen, waiting = {path}, [path]
    while waiting:
        if len(seen) > MAX_FOLLOWED:
            return None
        users = set(users_among(waiting.pop(), lines)) - seen
        seen |= users
        waiting += users
    return seen


def _package(path: str) -> str:
    folder = str(PurePosixPath(path).parent)
    return "." if folder == "." else f"./{folder}"
