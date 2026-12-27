# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A security finding counts as proven only when a test fails on the code as it is.

The test runs in Anka's sandbox, on a copy of the project, without network and without
credentials. Only a failing assertion proves a finding: a test that fails on a syntax error, an
import, or a collection problem proves nothing. Where there is no sandbox, or the project is not
trusted, nothing runs and the finding stays unproven.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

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


def _copy(root: Path, target: Path) -> None:
    shutil.copytree(
        root,
        target,
        symlinks=True,
        # Credentials in the project are not copied, so the test cannot even read them.
        ignore=shutil.ignore_patterns(*SKIPPED_NAMES),
    )


def prove(root: Path, test_source: str, trusted: bool, must_show: str = "") -> Proof:
    """Run the proof test on a copy of the project, inside the sandbox, and judge it."""
    if not trusted:
        return Proof(False, "the project is not trusted, so nothing was run")
    if not isolation_available():
        return Proof(False, "there is no sandbox here, so nothing was run")
    if len(test_source) > MAX_TEST_CHARS or f"def {TEST_NAME}(" not in test_source:
        return Proof(False, "the test is missing or too long")
    with tempfile.TemporaryDirectory(prefix="anka-proof-") as scratch_name:
        scratch = Path(scratch_name)
        copy = scratch / "project"
        _copy(root, copy)
        (copy / PROOF_FILE).write_text(test_source, encoding="utf-8")
        result = run_isolated(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                f"{PROOF_FILE}::{TEST_NAME}",
            ],
            cwd=copy,
            scratch=scratch,
            timeout_seconds=MAX_SECONDS,
            extra_env={"PYTHONDONTWRITEBYTECODE": "1"},
            writable=[copy],
        )
        return judge(result.returncode, result.output, must_show)
