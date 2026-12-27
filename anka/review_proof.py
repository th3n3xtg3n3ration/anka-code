# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A security finding counts as proven only when a test fails on the code as it is.

The test runs in Anka's sandbox, on a copy of the project, without network and without
credentials. It must prove three things: its assertion fails, the failure is the one the finding
names, and it ran the finding's own lines of the project (a small trace plugin records them, from
a folder outside the project). A test that replaces what it checks, writes into the project, or
never reaches the code proves nothing. Where there is no sandbox, or the project is not trusted,
nothing runs. Only Python can be proven this way; any other file stays a guess.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from anka.execution.isolation import isolation_available, run_isolated

PROOF_FILE = "anka_proof_test.py"
TEST_NAME = "test_proof"
MAX_TEST_CHARS = 4_000
MAX_SECONDS = 60.0
# Output that means the test never reached its assertion, so it says nothing about the code.
NOT_A_PROOF = (
    "ERROR",
    "ImportError",
    "ModuleNotFoundError",
    "SyntaxError",
    "IndentationError",
    "collected 0 items",
    "no tests ran",
)
SKIPPED_NAMES = {".git", "node_modules", ".venv", "venv", "__pycache__", ".env*", "*.pem", "*.key"}
# Replacing what a test checks would prove nothing about the code.
REPLACES = re.compile(
    r"monkeypatch|unittest\.mock|\bmock\b|\bpatch\b|setattr\(|__import__|importlib"
)
# Writing into the project would change what is tested.
WRITES = re.compile(
    r"write_text|write_bytes|\.write\(|unlink\(|rmtree|os\.remove|os\.rename|shutil\.|"
    r"open\([^)]*[\"'][wax+]"
)
TRACE_PLUGIN = """
import json
import os
import sys

import pytest

ROOT = os.path.abspath(os.environ.get("ANKA_PROOF_ROOT", ""))
# The copy is known by its last two folders, one of them a random name: the start of a path
# differs between its short and long forms on Windows, and a link may stand in it elsewhere.
PLACE = os.path.normcase(os.path.join(*ROOT.split(os.sep)[-2:]) + os.sep)
OUT = os.environ.get("ANKA_PROOF_TRACE", "")
PROOF_FILE = "@PROOF_FILE@"
HITS = set()


def _line(frame, event, arg):
    if event == "line":
        name = os.path.abspath(frame.f_code.co_filename)
        at = os.path.normcase(name).find(PLACE)
        inside = name[at + len(PLACE) :].replace(os.sep, "/")
        if at >= 0 and inside.endswith(".py") and inside != PROOF_FILE:
            HITS.add((inside, frame.f_lineno))
    return _line


def _call(frame, event, arg):
    return _line if event == "call" else None


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    sys.settrace(_call)
    try:
        yield
    finally:
        sys.settrace(None)


def pytest_sessionfinish(session):
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(sorted([name, line] for name, line in HITS), handle)
""".replace("@PROOF_FILE@", PROOF_FILE)
TRACE_NAME = "anka_proof_trace"


@dataclass(frozen=True)
class Proof:
    proven: bool
    reason: str  # Shown to the user: why it is proven, or why it is not.


def judge(returncode, output: str, must_show: str = "") -> Proof:
    """Only a failing assertion in the one proof test counts; with must_show, it has to be
    the failure the finding names, so a different assertion does not prove it."""
    if returncode == 0:
        return Proof(False, "the test passed, so the code does not show the finding")
    if any(marker in output for marker in NOT_A_PROOF):
        return Proof(False, "the test did not reach its assertion, so it proves nothing")
    if returncode == 1 and "AssertionError" in output:
        if must_show and must_show not in output:
            return Proof(False, "the test fails, but not for the reason the finding names")
        return Proof(True, "a test fails on the code as it is")
    return Proof(False, "the test failed for a reason that is not an assertion")


def touch_for(text: str, path: str, line: int) -> Optional[Tuple[str, int, int]]:
    """The lines a test must run: the finding's line, or the whole function that holds it.
    None for a file that is not Python: such a finding cannot be proven this way."""
    if not path.endswith(".py"):
        return None
    first, last = line, line
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return (path, first, last)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = node.end_lineno or node.lineno
            if node.lineno <= line <= end and (end - node.lineno) < (last - first or 10**9):
                first, last = node.lineno, end
    return (path, first, last)


def traced(hits, touch: Tuple[str, int, int]) -> bool:
    """Whether a line of the finding's place ran, in the project's own file."""
    path, first, last = touch
    return any(name == path and first <= number <= last for name, number in hits)


def _digests(folder: Path) -> Dict[str, str]:
    found = {}
    for current, folders, names in os.walk(folder):
        folders[:] = [name for name in folders if name not in SKIPPED_NAMES]
        for name in names:
            if name.endswith(".py"):
                path = Path(current) / name
                found[path.relative_to(folder).as_posix()] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
    return found


def _copy(root: Path, target: Path) -> None:
    shutil.copytree(
        root,
        target,
        symlinks=True,
        # Credentials in the project are not copied, so the test cannot even read them.
        ignore=shutil.ignore_patterns(*SKIPPED_NAMES),
    )


def prove(
    root: Path,
    test_source: str,
    trusted: bool,
    must_show: str = "",
    touch: Optional[Tuple[str, int, int]] = None,
) -> Proof:
    """Run the proof test on a copy of the project, inside the sandbox, and judge it."""
    if touch is None:
        return Proof(False, "the finding is not in a Python file, so no test can prove it")
    if not trusted:
        return Proof(False, "the project is not trusted, so nothing was run")
    if not isolation_available():
        return Proof(False, "there is no sandbox here, so nothing was run")
    if len(test_source) > MAX_TEST_CHARS or f"def {TEST_NAME}(" not in test_source:
        return Proof(False, "the test is missing or too long")
    if REPLACES.search(test_source):
        return Proof(False, "the test replaces what it checks, so it proves nothing")
    if WRITES.search(test_source):
        return Proof(False, "the test writes files, so it may change what it checks")
    with tempfile.TemporaryDirectory(prefix="anka-proof-") as scratch_name:
        scratch = Path(scratch_name)
        copy = scratch / "project"
        _copy(root, copy)
        (copy / PROOF_FILE).write_text(test_source, encoding="utf-8")
        plugin_folder = scratch / "plugin"
        plugin_folder.mkdir()
        (plugin_folder / f"{TRACE_NAME}.py").write_text(TRACE_PLUGIN, encoding="utf-8")
        trace = scratch / "trace.json"
        before = _digests(copy)
        result = run_isolated(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "-p",
                TRACE_NAME,
                f"{PROOF_FILE}::{TEST_NAME}",
            ],
            cwd=copy,
            scratch=scratch,
            timeout_seconds=MAX_SECONDS,
            extra_env={
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONPATH": str(plugin_folder),
                "ANKA_PROOF_ROOT": str(copy),
                "ANKA_PROOF_TRACE": str(trace),
            },
            writable=[copy],
        )
        if _digests(copy) != before:
            return Proof(False, "the test changed the project's files, so it proves nothing")
        proof = judge(result.returncode, result.output, must_show)
        if not proof.proven:
            return proof
        hits = (
            [tuple(item) for item in json.loads(trace.read_text(encoding="utf-8"))]
            if trace.is_file()
            else []
        )
        if not traced(hits, touch):
            return Proof(False, "the test never reached the code")
        return proof
