# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/agents stop: the one helper that runs stops; several are asked which; a number finds either kind."""

from types import SimpleNamespace

from anka.cli.shell import AnkaInteractiveShell


class Out:
    def __init__(self):
        self.lines = []

    def print(self, *parts, **_options):
        self.lines.extend(str(part) for part in parts if part)


class Task:
    def __init__(self, done):
        self._done = done

    def done(self):
        return self._done


def make(subs=(), background=()):
    """A console stand-in with the real stop methods, and calls recorded instead of stopped."""
    calls = []

    def stop_subagent(number):
        if number not in [item.number for item in subs if item.status == "running"]:
            raise LookupError(f"no sub-agent {number} is running")
        calls.append(("sub", number))
        return f"Stopped sub-agent {number}."

    def stop_background(key):
        calls.append(("bg", key))
        return f"Stopped background helper {key}."

    agent = SimpleNamespace(
        subagents=SimpleNamespace(items=list(subs)),
        background=SimpleNamespace(items=list(background)),
        stop_subagent=stop_subagent,
        stop_background=stop_background,
    )
    shell = SimpleNamespace(agent=agent, console=Out())
    shell._running_keys = lambda: AnkaInteractiveShell._running_keys(shell)
    shell._stop_key = lambda key: AnkaInteractiveShell._stop_key(shell, key)
    return shell, calls


def stop(shell, *rest):
    AnkaInteractiveShell._stop_subagent(shell, list(rest))


def sub(number, status="running"):
    return SimpleNamespace(number=number, status=status)


def bg(number, done=False):
    return SimpleNamespace(number=number, name="okur", task=Task(done))


def test_no_helper_running_says_so():
    shell, calls = make([sub(1, "done")], [bg(2, done=True)])
    stop(shell)
    assert calls == [] and shell.console.lines == ["No helper is running now."]


def test_the_one_helper_that_runs_stops():
    shell, calls = make([sub(2)])
    stop(shell)
    assert calls == [("sub", 2)]


def test_the_one_background_helper_that_runs_stops():
    shell, calls = make([], [bg(1)])
    stop(shell)
    assert calls == [("bg", "b1")]


def test_several_helpers_are_asked_and_none_stops():
    shell, calls = make([sub(2)], [bg(1)])
    stop(shell)
    assert calls == []
    assert shell.console.lines == ["Several helpers run: #2, b1. Which one? /agents stop 2"]


def test_a_number_is_a_sub_agent_first_and_a_background_helper_when_no_sub_agent_has_it():
    shell, calls = make([sub(2)], [bg(1)])
    stop(shell, "2")
    stop(shell, "1")
    assert calls == [("sub", 2), ("bg", "b1")]


def test_a_number_that_runs_nowhere_is_refused():
    shell, calls = make([sub(2)])
    stop(shell, "7")
    assert calls == []
    assert shell.console.lines == ["no sub-agent 7 is running"]
