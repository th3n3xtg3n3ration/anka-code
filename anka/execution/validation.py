# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Run a project's own tests against proposed changes before they are applied."""

from __future__ import annotations

import asyncio
import itertools
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Pattern, Sequence, Set, Tuple

from anka.conversation.tools import secret_files
from anka.execution import behaviour
from anka.execution.affected import (
    GO,
    NPM,
    PYTEST,
    SLOW_SECONDS,
    ProjectTests,
    seconds_allowed,
)
from anka.execution.behaviour import Difference
from anka.execution.boundaries import Twist, twists
from anka.execution.changes import TEST_SETTINGS, FileChange, is_test_file
from anka.execution.isolation import (
    CommandResult,
    isolation_available,
    run_isolated,
    runs_isolated,
)
from anka.execution.process import WINDOWS
from anka.execution.script_tests import RUNNABLE
from anka.execution.threads import in_thread
from anka.execution.toolchains import (
    NOT_DOWNLOADED,
    NOTHING_RAN,
    Obstacles,
    build_environment,
    find_test_commands,
    make_test_command,
    why_untested,
)
from anka.execution.untested import LineTrace, followed
from anka.execution.workspace_copy import (
    IGNORED_DIRECTORIES,
    copy_workspace,
    link_dependencies,
)
from anka.workspace import resolve_workspace_path

PYTEST_NO_TESTS = 5
# Files that hold words for a person, not code: a change to them is not a test question.
TEXT_ONLY = {".md", ".txt", ".rst"}
# Tests that take longer are not followed line by line.
MAX_TRACED_SECONDS = 20.0
TRACE_SECONDS = 60.0
# Trying other limits takes one run each.
MAX_TWISTED_SECONDS = 5.0
TWIST_SECONDS = 30.0
MAX_UNNOTICED = 3
# Running the same calls on the old and the new code; longer test runs are not followed.
MAX_BEHAVIOUR_TEST_SECONDS = 20.0
BEHAVIOUR_SECONDS = 10.0
# Confirming what differs, and making a difference small; one that is not made smaller is kept as found.
BEHAVIOUR_CONFIRM_SECONDS = 5.0
BEHAVIOUR_SHRINK_SECONDS = 5.0
ONLY_AFFECTED = "\n[Only tests that the change affects ran. All tests run as soon as these pass.]\n"
# Of what the user's own command printed, only the end is kept and goes back to the model.
MAX_CONDITION_CHARS = 4_000
# Where the model's own commands find the project's tools as well.
TOOL_FOLDERS = (".venv/bin", "venv/bin", "node_modules/.bin")
if WINDOWS:
    TOOL_FOLDERS = (".venv/Scripts", "venv/Scripts")
ONLY_PYTHON = "on Windows only commands of Python run in the sandbox, not {command}"


class ValidationStatus(str, Enum):
    """NOT_RUN is deliberately distinct from PASSED."""

    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"


# "12 passed" in a runner's summary, pytest's and jest's alike; the last one is the total.
PASSED_TESTS = re.compile(r"\b(\d+) passed\b")


def passed_count(output: str) -> int:
    """How many tests the runner says passed; 0 when its output does not say."""
    found = PASSED_TESTS.findall(output or "")
    return int(found[-1]) if found else 0


@dataclass
class ValidationReport:
    """What was executed against the proposed change, and what happened."""

    status: ValidationStatus
    reason: str = ""
    commands: List[str] = field(default_factory=list)
    output: str = ""
    duration_seconds: float = 0.0
    # Only tests that the change affects ran. For a change that is not applied yet, this is
    # always a failure, and before the change they did not fail.
    affected_only: bool = False

    @property
    def failure_excerpt(self) -> str:
        """Return the tail of the output, where test runners summarize failures."""
        return self.output[-8_000:] + (ONLY_AFFECTED if self.affected_only else "")


@dataclass
class ConditionResult:
    """How a command of the user ended on a copy of the project."""

    met: bool
    # Why it does not hold, in a few words.
    reason: str = ""
    # The end of what it printed.
    output: str = ""
    returncode: Optional[int] = None
    timed_out: bool = False
    # False when it could not be run at all, which no change to the project repairs.
    ran: bool = True
    duration_seconds: float = 0.0


def split_command(text: str) -> List[str]:
    """The words of a configured command; on Windows a backslash is part of a path."""
    if os.name != "nt":
        return shlex.split(text)
    words = shlex.shlex(text, posix=True, punctuation_chars=False)
    words.whitespace_split = True
    words.commenters = words.escape = ""
    return list(words)


@dataclass
class _Command:
    label: str
    argv: List[str]
    no_tests_code: Optional[int] = None
    ran: Optional[Pattern[str]] = None
    no_tests: Optional[Pattern[str]] = None
    missing: Optional[Pattern[str]] = None
    obstacles: Obstacles = ()


class WorkspaceValidator:
    """Copy the workspace, apply a change there, and run its tests in isolation."""

    def __init__(
        self,
        root_path: Path,
        commands: Sequence[str] = (),
        timeout_seconds: float = 300.0,
    ) -> None:
        self.root_path = root_path.resolve()
        self.commands = list(commands)
        self.timeout_seconds = timeout_seconds
        # What this folder is a copy of, if it is one.
        self.project: Optional[Path] = None
        self._cancelled = threading.Event()
        # The interpreter that worked last, and for which modules.
        self._python: Optional[Tuple[Tuple[str, ...], str]] = None
        # How long each whole suite took, or at least that long if it failed.
        self._seconds: Dict[str, float] = {}
        # Tests that say nothing when they run without the others.
        self._unsuitable: Set[Tuple[str, ...]] = set()

    async def validate_async(
        self,
        changes: Sequence[FileChange],
        originals: Sequence[FileChange] = (),
        whole: bool = False,
    ) -> ValidationReport:
        """Validate off the event loop, stopping the test process on cancellation.

        ``originals`` would undo what was changed in the workspace itself. With ``whole``,
        all tests decide, because nobody is there to repair what a few of them found.
        """
        # Not cleared but new: a run that is still stopping must not start again.
        self._cancelled = threading.Event()
        options: Dict[str, Any] = {"originals": originals} if originals and not whole else {}
        if whole:
            options["whole"] = True
        return await in_thread(lambda: self.validate(changes, **options), self._cancelled)

    async def current_async(
        self, affected_by: Optional[Sequence[str]] = None
    ) -> Optional[ValidationReport]:
        """Test the workspace as it is: everything, or only what these saved files affect.

        A cancellation takes effect once everything has stopped, so that a new run never
        competes with the old one. None: which tests are affected cannot be told.
        """
        self._cancelled = threading.Event()
        if affected_by is None:
            return await in_thread(lambda: self.validate([], whole=True), self._cancelled)
        paths = list(affected_by)
        return await in_thread(lambda: self._validate_affected(paths), self._cancelled)

    async def untested_async(
        self, changes: Sequence[FileChange], passed: ValidationReport
    ) -> Optional[Dict[str, List[int]]]:
        """Return new lines that no test runs; None when that is not known.

        ``passed`` is the result of the same tests. They run once more, because following
        every line slows them down and could make them fail.
        """
        if passed.duration_seconds > MAX_TRACED_SECONDS:
            return None
        code = await asyncio.to_thread(followed, changes)
        if not code:
            return None
        found: List[Dict[str, List[int]]] = []
        self._cancelled = threading.Event()
        work = asyncio.ensure_future(asyncio.to_thread(self.validate, changes, code, found))
        try:
            await asyncio.wait({work}, timeout=TRACE_SECONDS)
            if not work.done():
                # Wait until it has really ended, or it would run beside the next tests.
                self._cancelled.set()
                await asyncio.wait({work})
                work.exception()  # That it was cancelled is no news.
                return None
            await work
        except asyncio.CancelledError:
            self._cancelled.set()
            raise
        return found[0] if found else None

    async def unnoticed_async(
        self,
        changes: Sequence[FileChange],
        passed: ValidationReport,
        untested: Optional[Dict[str, List[int]]] = None,
    ) -> List[Twist]:
        """Return limits in new lines that could be the other way without a test failing."""
        if passed.duration_seconds > MAX_TWISTED_SECONDS:
            return []
        found: List[Twist] = []
        # A limit turned around can make a loop endless; that counts as noticed.
        patience = 4 * passed.duration_seconds + 5
        known, end = dict(self._seconds), time.monotonic() + TWIST_SECONDS
        try:
            for twist in await asyncio.to_thread(twists, changes, untested or {}):
                if time.monotonic() >= end or len(found) >= MAX_UNNOTICED:
                    break
                twisted = [twist.change if item.path == twist.path else item for item in changes]
                self._cancelled = threading.Event()
                work = asyncio.ensure_future(asyncio.to_thread(self.validate, twisted, whole=True))
                await asyncio.wait({work}, timeout=patience)
                if not work.done():
                    self._cancelled.set()
                    await asyncio.wait({work})
                    work.exception()
                elif (await work).status is ValidationStatus.PASSED:
                    found.append(twist)
        except asyncio.CancelledError:
            self._cancelled.set()
            raise
        finally:
            self._seconds = known  # Of runs with real code.
        return found

    async def behaviour_async(
        self, changes: Sequence[FileChange], passed: ValidationReport
    ) -> List[Difference]:
        """Return the ways the same calls differ on the old and the new code; see behaviour.py."""
        if passed.duration_seconds > MAX_BEHAVIOUR_TEST_SECONDS:
            return []
        self._cancelled = threading.Event()
        return await in_thread(lambda: self.behaviour(changes), self._cancelled)

    async def condition_async(self, command: str, changes: Sequence[FileChange]) -> ConditionResult:
        """Run the user's command off the event loop, stopping it on cancellation."""
        cancelled = threading.Event()
        try:
            return await asyncio.to_thread(self.condition, command, changes, cancelled)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    def condition(
        self,
        command: str,
        changes: Sequence[FileChange],
        cancelled: Optional[threading.Event] = None,
    ) -> ConditionResult:
        """Run a command of the user on the project with these changes, confined like tests.

        Every run gets a fresh copy: what the command writes reaches neither the project
        nor its next run, so it cannot make itself succeed. It never runs without a sandbox.
        """
        cancelled = cancelled or threading.Event()
        if not isolation_available():
            return ConditionResult(False, "no sandbox is available on this system", ran=False)
        argv = ["/bin/sh", "-c", command]
        if WINDOWS:  # Its shells do not start in there, so this is a program and its arguments.
            folders = [str(self.root_path / name) for name in TOOL_FOLDERS]
            search = os.pathsep.join([*folders, os.environ.get("PATH", "")])
            try:
                argv = split_command(command)
            except ValueError:
                argv = []
            if not runs_isolated(argv, search) or {"&&", "||", "|", ";", ">", "<"} & set(argv):
                return ConditionResult(False, ONLY_PYTHON.format(command=command), ran=False)
        with tempfile.TemporaryDirectory(prefix="anka-until-") as directory:
            scratch = Path(directory).resolve()
            try:
                project = self._copy(scratch, cancelled)
            except (OSError, RuntimeError) as exc:
                return ConditionResult(False, f"could not copy: {exc}", ran=False)
            self._write(project, changes)
            env, writable = self._environment(project)
            paths = [str(project / name) for name in TOOL_FOLDERS if (project / name).is_dir()]
            env["PATH"] = os.pathsep.join([*paths, os.environ.get("PATH", os.defpath)])
            result = run_isolated(
                argv,
                project,
                scratch,
                self.timeout_seconds,
                env,
                cancelled,
                writable=writable,
                hidden=self._hidden(),
            )
        met = result.returncode == 0 and not result.timed_out
        if result.timed_out:
            reason = f"it did not end within {self.timeout_seconds:.0f}s"
        else:
            reason = "" if met else f"it ended with exit code {result.returncode}"
        return ConditionResult(
            met,
            reason,
            result.output[-MAX_CONDITION_CHARS:],
            result.returncode,
            result.timed_out,
            duration_seconds=result.duration_seconds,
        )

    def behaviour(self, changes: Sequence[FileChange]) -> List[Difference]:
        """Record the calls the tests make on the new code, and replay them on both copies.

        Nothing runs without the sandbox, and a scenario that hangs is stopped by the runner.
        Each phase has its own time: the replays, the confirmation of what differs, and the
        making of each difference small.
        """
        cancelled = self._cancelled
        modules = behaviour.modules_of(changes)
        if not modules or not isolation_available():
            return []
        python = self._find_python_with_pytest(self._pytest_modules(self.root_path))
        if python is None:
            return []
        with tempfile.TemporaryDirectory(prefix="anka-behaviour-") as directory:
            scratch = Path(directory).resolve()
            (scratch / "new").mkdir()
            (scratch / "old").mkdir()
            try:
                new = self._copy(scratch / "new", cancelled)
                old = self._copy(scratch / "old", cancelled)
            except (OSError, RuntimeError):
                return []
            self._write(new, changes)
            self._write(
                old,
                [FileChange(item.path, item.before, item.before, item.mode) for item in changes],
            )
            commands = self._detect_commands(new)
            if not commands:
                return []
            recorder = behaviour.CallRecorder(scratch / "calls", new, modules)
            if (
                self._run(commands, new, scratch, cancelled, recorder).status
                is not ValidationStatus.PASSED
            ):
                return []
            scenarios = behaviour.scenarios(
                recorder.events(), behaviour.sources_of(changes), modules
            )
            if not scenarios:
                return []
            rounds = itertools.count(1)  # Every run writes its own files.

            def sides(seconds: float) -> Tuple[behaviour.RunRound, behaviour.RunRound]:
                deadline = time.monotonic() + seconds
                return (
                    self._behaviour_round(old, scratch, python, modules, deadline, "old", rounds),
                    self._behaviour_round(new, scratch, python, modules, deadline, "new", rounds),
                )

            run_old, run_new = sides(BEHAVIOUR_SECONDS)
            old_answers = behaviour.replay(scenarios, run_old)
            new_answers = behaviour.replay(scenarios, run_new)
            found = [
                index
                for index in range(len(scenarios))
                if behaviour.first_difference(old_answers[index], new_answers[index]) is not None
            ]
            # Only an answer that the old code gives again, and the new code too, is a difference.
            run_old, run_new = sides(BEHAVIOUR_CONFIRM_SECONDS)
            again_old = behaviour.replay([scenarios[index] for index in found], run_old)
            again_new = behaviour.replay([scenarios[index] for index in found], run_new)
            kept = [
                index
                for position, index in enumerate(found)
                if behaviour.same_answers(old_answers[index], again_old[position])
                and behaviour.same_answers(new_answers[index], again_new[position])
            ]
            shrink_old, shrink_new = sides(BEHAVIOUR_SHRINK_SECONDS)

            def pair(candidates: List[List[Dict[str, Any]]]) -> List[Tuple[Any, Any]]:
                old_side = behaviour.replay(candidates, shrink_old)
                new_side = behaviour.replay(candidates, shrink_new)
                return list(zip(old_side, new_side))

            differences = []
            for index in kept[: behaviour.MAX_SHRUNK]:
                hangs = behaviour.hanging(old_answers[index], new_answers[index])
                steps, old_done, new_done = behaviour.shrink(scenarios[index], pair, hangs)
                if (
                    behaviour.first_difference(old_done, new_done) is None
                    or behaviour.hanging(old_done, new_done) != hangs
                ):
                    steps, old_done, new_done = (
                        scenarios[index],
                        old_answers[index],
                        new_answers[index],
                    )
                where = behaviour.first_difference(old_done, new_done)
                if where is not None:
                    differences.append(behaviour.difference_of(steps, old_done, new_done, where))
        return behaviour.summarize(differences)

    def _behaviour_round(
        self,
        project: Path,
        scratch: Path,
        python: str,
        modules: Dict[str, str],
        deadline: float,
        side: str,
        rounds: Iterator[int],
    ) -> behaviour.RunRound:
        """Return a function that runs scenarios on one copy of the project, in the sandbox."""
        folder = scratch / "calls"
        env, writable = self._environment(project)

        def run(scenarios: Sequence[Any], start: int) -> Tuple[str, bool]:
            left = deadline - time.monotonic()
            if left <= 0 or self._cancelled.is_set():
                return "", True
            number = next(rounds)
            spec = folder / f"{side}-{number}.json"
            spec.write_text(
                json.dumps({"modules": modules, "scenarios": list(scenarios)}), encoding="utf-8"
            )
            out = folder / f"{side}-{number}.txt"
            result = run_isolated(
                [
                    python,
                    str(folder / behaviour.RUNNER),
                    str(spec),
                    str(out),
                    str(start),
                    str(len(scenarios)),
                ],
                project,
                scratch,
                max(1.0, left),
                env,
                self._cancelled,
                writable=writable,
                hidden=self._hidden(),
            )
            text = out.read_text(encoding="utf-8", errors="replace") if out.exists() else ""
            return text, result.timed_out or time.monotonic() >= deadline

        return run

    def validate(
        self,
        changes: Sequence[FileChange],
        code: Sequence[FileChange] = (),
        found: Optional[List[Dict[str, List[int]]]] = None,
        originals: Sequence[FileChange] = (),
        whole: bool = False,
    ) -> ValidationReport:
        """Test the workspace with these changes; without any, test it as it is.

        ``found`` receives the new lines of ``code`` that did not run, if that is known.
        When all tests take long, those the change affects run first. Only their failure
        counts: a change passes with the whole suite or not at all.
        """
        cancelled = self._cancelled
        if not isolation_available():
            return ValidationReport(
                ValidationStatus.NOT_RUN, "no sandbox is available on this system"
            )
        shortcut = found is None and not whole and not self.commands
        if shortcut and (changes or originals):
            failure = self._affected_failure(changes, originals, cancelled)
            if failure is not None:
                return failure
        with tempfile.TemporaryDirectory(prefix="anka-validate-") as directory:
            scratch = Path(directory).resolve()
            try:
                project = self._copy(scratch, cancelled)
            except (OSError, RuntimeError) as exc:
                return ValidationReport(ValidationStatus.NOT_RUN, f"could not copy: {exc}")
            self._write(project, changes)
            commands = self._detect_commands(project)
            if not commands:
                reason = why_untested(project) or "no runnable tests were found"
                if self._has_python_tests(project):
                    needed = " and ".join(self._pytest_modules(project))
                    reason = f"no Python with {needed} was found; create a .venv for the project"
                # A change to text files only has nothing to test: no reason is said about tests.
                if changes and all(Path(item.path).suffix.lower() in TEXT_ONLY for item in changes):
                    reason = "no runnable tests were found"
                return ValidationReport(ValidationStatus.NOT_RUN, reason)
            if found is None:
                return self._run(commands, project, scratch, cancelled)
            trace = LineTrace(scratch / "lines", project, code)
            report = self._run(commands, project, scratch, cancelled, trace)
            if report.status is ValidationStatus.PASSED:
                untested = trace.untested()
                found.extend([] if untested is None else [untested])
            return report

    def _copy(self, scratch: Path, cancelled: threading.Event) -> Path:
        project = scratch / "project"
        project.mkdir()
        copy_workspace(self.root_path, project, cancelled)
        link_dependencies(self.root_path, project)
        return project

    @staticmethod
    def _write(project: Path, changes: Sequence[FileChange]) -> None:
        for change in changes:
            target = resolve_workspace_path(project, change.path)
            if change.after is None:
                target.unlink(missing_ok=True)
                continue
            created = not target.exists()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(change.after)
            if created:
                target.chmod(change.mode)

    def _affected_failure(
        self,
        changes: Sequence[FileChange],
        originals: Sequence[FileChange],
        cancelled: threading.Event,
    ) -> Optional[ValidationReport]:
        """Run the affected tests alone if that saves time; return only a failure.

        They must have passed alone before the change: some tests need others to run
        first, and what failed before is not for this shortcut to judge.
        """
        if self._seconds and max(self._seconds.values()) < SLOW_SECONDS:
            return None
        contents = {change.path: change.after for change in changes}
        tests = ProjectTests(self.root_path, contents, [item.path for item in originals])
        for label in (PYTEST, GO, NPM):
            seconds = seconds_allowed(
                self._seconds.get(label), len(tests.all[label]), self.timeout_seconds
            )
            targets = tests.affected(label) if seconds else []
            if not targets or tuple(targets) in self._unsuitable:
                continue
            failed, report = self._run_affected(label, targets, changes, seconds, cancelled, tests)
            if failed:
                failed_before, _ = self._run_affected(
                    label, targets, originals, seconds, cancelled, tests
                )
                if failed_before is False:
                    return report
            if failed is not False:
                self._unsuitable.add(tuple(targets))
        return None

    def _validate_affected(self, paths: Sequence[str]) -> Optional[ValidationReport]:
        """Run only the tests that files saved in the workspace affect."""
        cancelled = self._cancelled
        if self.commands or not isolation_available():
            return None
        scripts = all(path.endswith(RUNNABLE) for path in paths)
        if any(Path(path).name in TEST_SETTINGS for path in paths) or not (
            scripts or all(path.endswith(".py") for path in paths)
        ):
            return None  # Any test may read such a file.
        if scripts and not all((self.root_path / path).is_file() for path in paths):
            return None  # The tools do not know who used a deleted file.
        label = NPM if scripts else PYTEST
        tests = ProjectTests(self.root_path, {}, paths)
        targets = tests.affected(label, all_of_them=True)
        if not targets:
            return None
        return self._run_affected(
            label, targets, (), self.timeout_seconds, cancelled, tests, all_of_them=True
        )[1]

    def _run_affected(
        self,
        label: str,
        targets: List[str],
        changes: Sequence[FileChange],
        seconds: float,
        cancelled: threading.Event,
        tests: ProjectTests,
        all_of_them: bool = False,
    ) -> Tuple[Optional[bool], Optional[ValidationReport]]:
        """Return whether these tests fail (None: not known), and the report if any ran.

        With ``all_of_them``, a pass counts only if no affected test was left out. They get a copy of their own, so that they leave nothing behind for the whole suite.
        """
        with tempfile.TemporaryDirectory(prefix="anka-affected-") as directory:
            scratch = Path(directory).resolve()
            try:
                project = self._copy(scratch, cancelled)
            except (OSError, RuntimeError):
                return None, None
            self._write(project, changes)
            commands = [item for item in self._detect_commands(project) if item.label == label]
            if not commands or not runs_isolated(commands[0].argv):
                return None, None
            run = tests.run(label, targets, project, scratch / "affected", all_of_them)
            if not run.targets:
                return False, None
            env, writable = self._environment(project)
            argv, env = run.command(commands[0].argv, env)
            result = run_isolated(
                argv,
                project,
                scratch,
                seconds,
                env,
                cancelled,
                writable=writable,
                hidden=self._hidden(),
            )
            failed = run.failed(result)
            if failed is None or (failed and NOT_DOWNLOADED.search(result.output)):
                return None, None
            if not failed and result.returncode != 0:
                return False, None  # No failure to show, but no success either.
            return failed, ValidationReport(
                ValidationStatus.FAILED if failed else ValidationStatus.PASSED,
                f"{run.label} exited with code {result.returncode}" if failed else "",
                [run.label],
                f"$ {run.label}\n{result.output}\n",
                result.duration_seconds,
                affected_only=True,
            )

    def _environment(self, project: Path) -> Tuple[Dict[str, str], List[Path]]:
        env, writable = build_environment(self.root_path, self.project)
        env["PYTHONPATH"] = os.pathsep.join([str(project / "src"), str(project)])
        return env, writable

    def _hidden(self) -> List[Path]:
        """What the copy lacks must not be read from the project either; links lead there."""
        return secret_files(self.root_path, *([self.project] if self.project else []))

    def _run(
        self,
        commands: List[_Command],
        project: Path,
        scratch: Path,
        cancelled: threading.Event,
        trace: Optional[LineTrace] = None,
    ) -> ValidationReport:
        report = ValidationReport(ValidationStatus.NOT_RUN, "no tests were collected")
        closed = [item.label for item in commands if not runs_isolated(item.argv)]
        if closed:  # Passing the others would say too much.
            report.reason = ONLY_PYTHON.format(command=", ".join(closed))
            return report
        env, writable = self._environment(project)
        if trace is not None:
            env = trace.environment(env)
        for command in commands:
            result = run_isolated(
                command.argv if trace is None else trace.command(command.argv),
                project,
                scratch,
                self.timeout_seconds,
                env,
                cancelled,
                writable=writable,
                hidden=self._hidden(),
            )
            if trace is None:
                self._remember_seconds(command.label, result)
            report.commands.append(command.label)
            report.output += f"$ {command.label}\n{result.output}\n"
            report.duration_seconds += result.duration_seconds
            if command.no_tests_code is not None and result.returncode == command.no_tests_code:
                report.commands.pop()  # Only what tested something is named.
                continue
            if result.returncode != 0 and (
                NOT_DOWNLOADED.search(result.output)
                or (command.missing is not None and command.missing.search(result.output))
            ):
                # That says nothing about the change.
                report.status = ValidationStatus.NOT_RUN
                report.reason = (
                    f"{command.label} needs packages that are not downloaded yet; "
                    "run it once yourself"
                )
                return report
            if result.returncode not in (0, None):
                if command.no_tests is not None and command.no_tests.search(result.output):
                    report.commands.pop()
                    continue
                for pattern, reason in command.obstacles:
                    if pattern.search(result.output):
                        report.status = ValidationStatus.NOT_RUN
                        report.reason = reason
                        return report
            if result.returncode != 0:
                report.status = ValidationStatus.FAILED
                report.reason = self._describe_failure(command, result)
                return report
            if command.ran is not None and not command.ran.search(result.output):
                if report.status is not ValidationStatus.PASSED:
                    report.reason = NOTHING_RAN
                report.commands.pop()
                continue
            report.status = ValidationStatus.PASSED
            report.reason = ""
        return report

    def _remember_seconds(self, label: str, result: CommandResult) -> None:
        if result.returncode == 0:
            self._seconds[label] = result.duration_seconds
        elif result.duration_seconds >= SLOW_SECONDS:
            # A quick failure says nothing, because the first one ends the run.
            known = self._seconds.get(label, 0.0)
            self._seconds[label] = max(known, result.duration_seconds)

    def _describe_failure(self, command: _Command, result: CommandResult) -> str:
        if result.timed_out:
            return f"{command.label} exceeded {self.timeout_seconds:.0f}s"
        return f"{command.label} exited with code {result.returncode}"

    def test_command(self) -> str:
        """The tests /test runs, as one shell line; empty when no tests were found."""
        found = self._detect_commands(self.root_path)
        return " && ".join(item.label if self.commands else shlex.join(item.argv) for item in found)

    def _detect_commands(self, project: Path) -> List[_Command]:
        if self.commands:
            return [_Command(value, split_command(value)) for value in self.commands]

        detected: List[_Command] = []
        if self._has_python_tests(project):
            python = self._find_python_with_pytest(self._pytest_modules(project))
            if python:
                detected.append(
                    _Command(
                        PYTEST,
                        [python, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
                        no_tests_code=PYTEST_NO_TESTS,
                    )
                )
        if self._has_npm_tests(project) and shutil.which("npm"):
            detected.append(_Command(NPM, ["npm", "test", "--silent"]))
        detected += [
            _Command(
                item.label,
                item.argv,
                ran=item.ran,
                no_tests=item.no_tests,
                missing=item.missing,
                obstacles=item.obstacles,
            )
            for item in find_test_commands(project)
        ]
        if not detected and not self._has_python_tests(project):
            fallback = make_test_command(project)
            detected += [_Command(fallback.label, fallback.argv)] if fallback else []
        return detected

    @staticmethod
    def _has_python_tests(project: Path) -> bool:
        for root, directories, files in os.walk(project):
            directories[:] = [name for name in directories if name not in IGNORED_DIRECTORIES]
            relative = Path(root).relative_to(project)
            if any(
                name.endswith(".py")
                and name != "conftest.py"
                and is_test_file((relative / name).as_posix())
                for name in files
            ):
                return True
        return False

    @staticmethod
    def _has_npm_tests(project: Path) -> bool:
        try:
            manifest = json.loads((project / "package.json").read_text(encoding="utf-8"))
            script = manifest.get("scripts", {}).get("test", "")
        except (OSError, ValueError, AttributeError):
            return False
        return bool(script) and "no test specified" not in script

    @staticmethod
    def _pytest_modules(project: Path) -> List[str]:
        """Return what the tests need to run at all.

        An interpreter without the project's pytest plugin fails every async
        test, which would be blamed on the change being tested.
        """
        declared = ""
        for name in ("pyproject.toml", "setup.cfg", "tox.ini", "pytest.ini"):
            try:
                declared += (project / name).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
        for path in project.glob("requirements*.txt"):
            declared += path.read_text(encoding="utf-8", errors="replace")
        uses_asyncio = "asyncio_mode" in declared or "pytest-asyncio" in declared
        return ["pytest", "pytest_asyncio"] if uses_asyncio else ["pytest"]

    def _find_python_with_pytest(self, modules: Sequence[str] = ("pytest",)) -> Optional[str]:
        inner = "Scripts/python.exe" if WINDOWS else "bin/python"
        candidates = [str(self.root_path / directory / inner) for directory in (".venv", "venv")]
        candidates += [shutil.which("python3") or ""]
        candidates += [shutil.which("python") or ""] if WINDOWS else []
        candidates.append(sys.executable)
        if self._python is not None and self._python[0] == tuple(modules):
            known = self._python[1]
            # A .venv made in the meantime comes first.
            if Path(known).exists() and known == next(
                (item for item in candidates if item and Path(item).exists()), None
            ):
                return known
        for candidate in candidates:
            if not candidate or not Path(candidate).exists():
                continue
            # In the sandbox: a .venv can be part of a repository, or changed by a command.
            with tempfile.TemporaryDirectory(prefix="anka-python-") as folder:
                scratch = Path(folder).resolve()
                argv = [candidate, "-I", "-c", f"import {', '.join(modules)}"]
                try:
                    probe = run_isolated(argv, scratch, scratch, 30.0)
                except (OSError, RuntimeError):
                    continue
            if probe.returncode == 0:
                self._python = (tuple(modules), candidate)
                return candidate
        return None
