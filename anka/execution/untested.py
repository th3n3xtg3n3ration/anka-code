# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Which new lines no test runs; Python is followed here, Go and JavaScript by their own tools."""

from __future__ import annotations

import ast
import difflib
import json
import os
import re
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Pattern, Sequence, Set, Tuple

from anka.execution.changes import FileChange, decides_tests
from anka.execution.script_runner import find_runner
from anka.execution.untested_ranges import (
    SCRIPTS,
    go_ranges,
    lines_not_run,
    read_record,
    script_ranges,
)

MAX_RESULT_BYTES = 5_000_000
REPORT = "report"
# Python loads this by itself in every process that has the folder on its path, so
# programs that tests start are followed as well. Each line is noted at once: a server
# that gets killed has no chance to do it at its end.
TRACER = r"""\
import importlib.machinery, importlib.util, json, os, re, sys, threading

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "files.json"), encoding="utf-8") as source:
    WANTED = set(json.load(source))
OUT = os.open(os.path.join(HERE, "out"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
KNOWN, SEEN = {}, set()


def follow(name):
    def local(frame, event, _argument):
        if event == "line" and (name, frame.f_lineno) not in SEEN:
            SEEN.add((name, frame.f_lineno))
            note([name, frame.f_lineno])
        return local

    return local


def note(what):
    try:
        os.write(OUT, (json.dumps(what) + "\n").encode())
    except OSError:
        pass


def trace(frame, _event, _argument):
    name = frame.f_code.co_filename
    if name not in KNOWN:
        real = os.path.realpath(name)
        KNOWN[name] = follow(real) if real in WANTED else None
    return KNOWN[name]


def escapes(command, env):
    # A Python without this folder does not load this file, so what it runs is unknown.
    env = os.environ if env is None else env
    if HERE not in str(env.get("PYTHONPATH", "")):
        return True
    words = [os.fsdecode(word) for word in ([command] if isinstance(command, str) else command)]
    if not any("python" in word.lower() for word in words):
        return False
    return any(re.match(r"-[A-Za-z]*[IES]", word) for text in words for word in text.split())


def watch(event, arguments):
    if event != "subprocess.Popen":
        return
    try:
        if escapes(arguments[1], arguments[3]):
            note("escaped")
    except Exception:
        pass


sys.addaudithook(watch)
threading.settrace(trace)
sys.settrace(trace)
# The interpreter's own file of this name comes afterwards.
others = [path for path in sys.path if os.path.abspath(path) != HERE]
spec = importlib.machinery.PathFinder.find_spec("sitecustomize", others)
if spec is not None and spec.loader is not None:
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
"""
# Says whether anything else, such as a coverage tool, took the place of the tracer.
PLUGIN = """\
import sys

import sitecustomize


def pytest_unconfigure():
    own = sys.gettrace() is getattr(sitecustomize, "trace", 0)
    sitecustomize.note("complete" if own else "replaced")
"""
WORD = re.compile(r"[^\W\d]\w*")
# Line ends as the languages count them; splitlines() knows more, such as form feeds.
ROWS, PYTHON_ROWS = re.compile(r"\n"), re.compile(r"\r\n|\r|\n")
LONG_FILE = 2_000
SKIPPED = (ast.Pass, ast.Break, ast.Continue, ast.Global, ast.Nonlocal, ast.Try)


class LineTrace:
    """Follow the changed files through one run of the tests."""

    def __init__(self, folder: Path, project: Path, changes: Sequence[FileChange]) -> None:
        self.folder = folder
        self.changes = list(changes)
        self.project = project
        self.files = {
            str((project / item.path).resolve()): item.path
            for item in changes
            if item.path.endswith(".py")
        }
        folder.mkdir()
        (folder / "files.json").write_text(json.dumps(list(self.files)), encoding="utf-8")
        (folder / "sitecustomize.py").write_text(TRACER, encoding="utf-8")
        (folder / "anka_lines.py").write_text(PLUGIN, encoding="utf-8")

    def environment(self, env: Dict[str, str]) -> Dict[str, str]:
        env = dict(env)
        if self.files:
            paths = (str(self.folder), env.get("PYTHONPATH"))
            env["PYTHONPATH"] = os.pathsep.join(item for item in paths if item)
            env["PYTEST_ADDOPTS"] = "-p anka_lines"
        if any(item.path.endswith(SCRIPTS) for item in self.changes):
            env["NODE_V8_COVERAGE"] = str(self.folder / "node")
        return env

    def command(self, argv: List[str]) -> List[str]:
        """Let Go, Jest, and Vitest record what they run."""
        if argv and any(item.path.endswith(SCRIPTS) for item in self.changes):
            runner = find_runner(argv, self.project)
            measured = runner.measured(self.folder / REPORT) if runner else None
            if measured is not None:
                return measured
        if argv[:2] != ["go", "test"] or not any(x.path.endswith(".go") for x in self.changes):
            return argv
        # Tests of one package may be there for the code of another.
        return [*argv[:2], f"-coverprofile={self.folder / 'go'}", "-coverpkg=./...", *argv[2:]]

    def untested(self) -> Optional[Dict[str, List[int]]]:
        """Return new lines that did not run, by file; None if no file could be followed."""
        try:
            return self._untested()
        except (ArithmeticError, LookupError, TypeError, ValueError, RecursionError, MemoryError):
            return None  # The tests can write anything into these files.

    def _untested(self) -> Optional[Dict[str, List[int]]]:
        found: Dict[str, List[int]] = {}
        ran = self.lines() if self.files else None
        if ran is not None:
            python = [item for item in self.changes if item.path in ran]
            found.update((item.path, not_run(item, ran[item.path])) for item in python)
        texts = {item.path: item.content for item in self.changes}
        real = {str((self.project / path).resolve()): path for path in texts}
        scripts = {place: texts[path] for place, path in real.items() if path.endswith(SCRIPTS)}
        go = {path: text for path, text in texts.items() if path.endswith(".go")}
        ranges = {
            real[place]: (item, "utf-16-le")
            for place, item in script_ranges(
                self.folder / "node", scripts, self.folder / REPORT / "coverage-final.json"
            ).items()
        }
        followed_go = go_ranges(self.folder / "go", _go_module(self.project), go)
        ranges.update((path, (item, "utf-8")) for path, item in followed_go.items())
        for item in self.changes:
            if item.path in ranges:
                processes, encoding = ranges[item.path]
                new = new_lines(item)
                found[item.path] = lines_not_run(item.content, new, processes, encoding)
        return {path: lines for path, lines in found.items() if lines} if found else None

    def lines(self) -> Optional[Dict[str, Set[int]]]:
        """Return the lines that ran, or None if that is not known for sure."""
        data = read_record(self.folder / "out", MAX_RESULT_BYTES)
        if data is None:
            return None
        ran: Dict[str, Set[int]] = {name: set() for name in self.files.values()}
        complete = False
        for line in data.splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                return None
            if item == "complete":
                complete = True
            elif (
                isinstance(item, list)
                and len(item) == 2
                and isinstance(item[0], str)
                and isinstance(item[1], int)
                and item[0] in self.files
            ):
                ran[self.files[item[0]]].add(item[1])
            else:
                return None
        return ran if complete else None


def followed(changes: Sequence[FileChange]) -> List[FileChange]:
    """Return the changes whose new lines can be followed."""
    return [
        item
        for item in changes
        if item.path.endswith((".py", ".go", *SCRIPTS))
        and item.after
        and not decides_tests(item.path)
        and (new_statements(item) if item.path.endswith(".py") else new_lines(item))
    ]


def _go_module(project: Path) -> str:
    try:
        text = (project / "go.mod").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    named = re.search(r'^module\s+"?([^\s"]+)', text, re.MULTILINE)
    return named[1] if named else ""


def not_run(change: FileChange, ran: Set[int]) -> List[int]:
    """Return the first lines of new Python statements that did not run."""
    missed = {
        first
        for first, last in new_statements(change)
        if not ran.intersection(range(first, last + 1))
    }
    return sorted(missed)


def new_lines(change: FileChange) -> Set[int]:
    new: Set[int] = set()
    rows = PYTHON_ROWS if change.path.endswith(".py") else ROWS
    before, after = _without_renames(change.original, change.content, rows)
    # Comparing every blank line with every other takes minutes in a very long file.
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=len(after) > LONG_FILE)
    for kind, _, _, start, end in matcher.get_opcodes():
        if kind != "equal":
            new.update(range(start + 1, end + 1))
    return new


def new_statements(change: FileChange) -> List[Tuple[int, int]]:
    """Return first and last line of each statement with new text, without its body."""
    try:
        tree = ast.parse(change.after or b"")
    except (SyntaxError, ValueError):  # Such as syntax newer than Anka's own Python.
        return []
    lines = PYTHON_ROWS.split(change.content)
    new = new_lines(change)
    return [
        span for span in _statements(tree, lines) if new.intersection(range(span[0], span[1] + 1))
    ]


def _without_renames(before: str, after: str, rows: Pattern[str]) -> Tuple[List[str], List[str]]:
    """Return the lines of both, with the same mark for names that only one of them has.

    A line in which nothing but a name changed throughout the file is no new behavior.
    """
    old, new = set(WORD.findall(before)), set(WORD.findall(after))

    def marked(text: str, gone: Set[str]) -> List[str]:
        return rows.split(WORD.sub(lambda word: "\0" if word[0] in gone else word[0], text))

    return marked(before, old - new), marked(after, new - old)


def _statements(node: ast.AST, lines: List[str]) -> Iterator[Tuple[int, int]]:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.If) and _never_tested(child.test):
            continue
        # Python 3.9 leaves out the test of "while True".
        constant = isinstance(getattr(child, "test", None), ast.Constant)
        if isinstance(child, ast.stmt) and _has_code(child) and not constant:
            last = child.end_lineno or child.lineno
            body = getattr(child, "body", None) or getattr(child, "cases", None)
            if body:
                inner = getattr(body[0], "pattern", body[0])
                last = max(child.lineno, inner.lineno - 1)
            if "pragma: no cover" in "".join(lines[child.lineno - 1 : last]):
                continue
            yield child.lineno, last
        yield from _statements(child, lines)


def _has_code(node: ast.stmt) -> bool:
    if isinstance(node, SKIPPED) or type(node).__name__ == "TryStar":
        return False
    if isinstance(node, ast.AnnAssign) and node.value is None:
        return False
    return not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))


def _never_tested(test: ast.expr) -> bool:
    names = {getattr(item, "id", getattr(item, "attr", "")) for item in ast.walk(test)}
    return bool(names & {"__name__", "TYPE_CHECKING"})


def places(untested: Dict[str, List[int]], limit: int = 8) -> str:
    """Write lines the way people look them up: a.py:3, 7-9."""
    parts = []
    for path, lines in untested.items():
        ranges: List[List[int]] = []
        for line in lines:
            if ranges and line == ranges[-1][1] + 1:
                ranges[-1][1] = line
            else:
                ranges.append([line, line])
        shown = [str(a) if a == b else f"{a}-{b}" for a, b in ranges[:limit]]
        more = [f"+{len(ranges) - limit}"] if len(ranges) > limit else []
        parts.append(f"{path}:{', '.join(shown + more)}")
    more = [f"+{len(parts) - limit}"] if len(parts) > limit else []
    return "; ".join(parts[:limit] + more)
