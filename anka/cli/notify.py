# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Ask for the user's attention: the terminal's bell, or a notification on the desktop."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List, Optional, Sequence, Tuple

from anka.cli.language import t
from anka.cli.quiet import is_quiet
from anka.execution.parking import question_sentence
from anka.execution.validation import passed_count
from anka.kernel.store import CANCELLED, FAILED, SUCCEEDED

# A turn that took longer than this is worth a look when it ends.
LONG_TURN_SECONDS = 30.0
# Tasks that end this close together give one notice with their count.
GROUP_SECONDS = 4.0
TOOL_SECONDS = 5.0
MAX_NAME_CHARS = 40
# Arguments, not source text: nothing in them is read as AppleScript.
APPLESCRIPT = (
    "on run argv",
    "display notification (item 1 of argv) with title (item 2 of argv)",
    "end run",
)
SOUND = ' sound name "Glass"'


@dataclass(frozen=True)
class Result:
    """How something ended, as the notice words it. It comes from the run's own records."""

    # "done", "limit" (a limit was reached), "error", or "stopped" (by the user or a refusal).
    kind: str = "done"
    # "passed" or "failed" when the tests of the project were run; empty when not.
    tests: str = ""
    count: int = 0  # The tests that passed, when the runner said how many.


DONE = Result()


def of_turn(report: Any) -> Result:
    """The result of a request, from its report."""
    kind = {"done": "done", "stopped": "limit"}.get(report.status, "stopped")
    validation = report.validation
    if validation is None or validation.status.value == "not_run":
        return Result(kind)
    if validation.status.value == "passed":
        return Result(kind, "passed", passed_count(validation.output))
    return Result(kind, "failed")


def of_task(record: Any) -> Result:
    """The result of a queued task, from its record and the result stored with it."""
    result = record.result or {}
    tests = result.get("validation") or ""
    if record.status == SUCCEEDED:
        return Result(
            "done", "passed" if tests == "passed" else "", result.get("tests_passed") or 0
        )
    if record.status == FAILED:
        return Result("done", "failed") if tests == "failed" else Result("error")
    if record.status == CANCELLED:
        return Result("stopped")
    return Result("error")


def sentence(result: Result) -> str:
    if result.kind == "limit":
        return t("Anka stopped at a limit")
    if result.kind == "error":
        return t("Anka stopped with an error")
    if result.kind == "stopped":
        return t("Anka stopped")
    if result.tests == "failed":
        return t("Tests failed")
    if result.tests == "passed":
        if result.count:
            return t("{count} tests passed", count=result.count)
        return t("Tests passed")
    return t("Anka is done")


def summary(results: Sequence[Result]) -> str:
    """One notice for several tasks: only their counts, never their names."""
    stopped = sum(1 for item in results if item.kind != "done")
    failed = sum(1 for item in results if item.kind == "done" and item.tests == "failed")
    return t(
        "Anka finished {count} tasks: {done} done, {failed} failed, {stopped} stopped",
        count=len(results),
        done=len(results) - stopped - failed,
        failed=failed,
        stopped=stopped,
    )


def folder_name(root: Path) -> str:
    """The only thing of a project that a notification shows, without odd characters.

    A folder can be called anything, and notification programs read markup.
    """
    kept = "".join(char if char.isalnum() or char in "._" else " " for char in root.name)
    return " ".join(kept.split())[:MAX_NAME_CHARS]


def _start(command: List[str]) -> threading.Thread:
    """Run a notification program beside the work; it must not hold anything up."""

    def run() -> None:
        try:
            subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=TOOL_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def _hints_sound(tool: str) -> bool:
    """Whether this notify-send can name a sound; its help says so."""
    try:
        done = subprocess.run(
            [tool, "--help"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=TOOL_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return b"--hint" in done.stdout


class Notifier:
    """Ring or show a notification, but only where a person sits at a terminal.

    Queued tasks have no terminal: they use only the desktop, never the bell.
    """

    def __init__(
        self,
        how: str,
        root: Path,
        ring: Optional[Callable[[], None]] = None,
        start: Callable[[List[str]], Any] = _start,
        sound: bool = False,
        quiet: str = "",
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.how = how
        # Quiet hours such as 22:00-08:00: notices wait, and a question never does.
        self.quiet = quiet
        self.clock = clock
        self._held: List[str] = []
        self.root = root.resolve()
        self.ring = ring or (lambda: None)
        self.start = start
        self.sound = sound
        self._lock = threading.Lock()
        self._ended: List[Result] = []
        self._timer: Optional[threading.Timer] = None
        self._sent: List[threading.Thread] = []  # Still running: a process may end before them.

    def needs_you(self) -> None:
        """Anka waits for an approval or an answer."""
        self._send(t("Anka needs you"), terminal=True, question=True)

    def window_needs_you(self) -> None:
        """The window is hidden and Anka waits for an approval or an answer."""
        self._send(t("Anka needs you"), terminal=False, question=True)

    def window_kept(self) -> None:
        """The window was hidden while work runs: how to get it back."""
        self._send(t("Anka goes on working. Bring the window back with: anka desktop"), False)

    def window_ended(self, result: Result = DONE) -> None:
        """The window is hidden and a turn or a task ended: the notice is always sent."""
        self._send(sentence(result), terminal=False)

    def turn_ended(self, seconds: float, result: Result = DONE) -> None:
        if seconds > LONG_TURN_SECONDS:
            self._send(sentence(result), terminal=True)

    def turn_failed(self, seconds: float) -> None:
        if seconds > LONG_TURN_SECONDS:
            self._send(sentence(Result("error")), terminal=True)

    def task_waiting(self, record: Any) -> None:
        """A queued task waits for the user's answer: one sentence with its name and its question."""
        if self.how != "desktop" or not record.question:
            return
        name = " ".join(record.description.split())[:60]
        text = t(
            "Anka waits for you: {task} ({question})",
            task=name,
            question=question_sentence(record.question),
        )
        self._send(text, terminal=False, question=True)

    def task_ended(self, record: Any) -> None:
        """A queued task ended. Those that end close together give one notice."""
        if self.how != "desktop":
            return
        with self._lock:
            self._ended.append(of_task(record))
            if self._timer is None:
                self._timer = threading.Timer(GROUP_SECONDS, self.flush)
                self._timer.daemon = True
                self._timer.start()

    def flush(self, wait: bool = False) -> None:
        """Send the notice for the tasks that ended. Work never waits for it, except at the end.

        ``wait`` is for the end of the process: the notice program then gets a few seconds.
        """
        with self._lock:
            ended, self._ended = self._ended, []
            timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
        if ended:
            text = sentence(ended[0]) if len(ended) == 1 else summary(ended)
            self._send(text, terminal=False)
        if wait:
            with self._lock:
                sent, self._sent = self._sent, []
            for thread in sent:
                thread.join(TOOL_SECONDS)

    def notice(self, text: str) -> None:
        """A plain notice for the desktop, such as a standing order that needs the user."""
        self._send(text, terminal=False)

    def release(self) -> None:
        """Tell what waited in quiet hours, once they are over."""
        if self._held and not is_quiet(self.quiet, self.clock()):
            with self._lock:
                held, self._held = self._held, []
            self._deliver(t("Held in quiet hours: {texts}", texts="; ".join(held)), False)

    def _send(self, text: str, terminal: bool, question: bool = False) -> None:
        if not question and is_quiet(self.quiet, self.clock()):
            with self._lock:
                self._held.append(text)
            return
        self.release()
        self._deliver(text, terminal)

    def _deliver(self, text: str, terminal: bool) -> None:
        # Output that goes into a file or a pipe has nobody in front of it.
        if self.how == "off" or (terminal and not sys.stdout.isatty()):
            return
        name = folder_name(self.root)
        command, sounded = None, False
        if self.how == "desktop":
            command, sounded = self._desktop(f"{text} · {name}" if name else text)
        if command:
            started = self.start(command)
            if isinstance(started, threading.Thread):
                with self._lock:
                    self._sent.append(started)
        # The bell also stands in for a sound the desktop cannot make, and where there is no
        # program for the desktop; a queued task never rings it into a log file.
        if terminal and (command is None or (self.sound and not sounded)):
            self.ring()

    def _desktop(self, text: str) -> Tuple[Optional[List[str]], bool]:
        """The command that shows the notice, and whether it also plays the sound."""
        if sys.platform == "darwin":
            tool = self._tool("osascript")
            if not tool:
                return None, False
            lines = list(APPLESCRIPT)
            if self.sound:
                lines[1] += SOUND
            script = [part for line in lines for part in ("-e", line)]
            return [tool, *script, text, "Anka"], True
        if sys.platform.startswith("linux"):
            tool = self._tool("notify-send")
            if not tool:
                return None, False
            hint = ["--hint=string:sound-name:message-new-instant"]
            if self.sound and _hints_sound(tool):
                return [tool, "--app-name=Anka", *hint, "--", "Anka", text], True
            return [tool, "--app-name=Anka", "--", "Anka", text], not self.sound
        # Windows: only the bell, until a notice there can be sent without a dependency.
        return None, False

    def _tool(self, name: str) -> Optional[str]:
        found = shutil.which(name)
        if not found:
            return None
        path = Path(found).resolve()
        # With "." in the search path a project could bring this program itself.
        return None if self.root in path.parents else str(path)
