# ruff: noqa: F811
# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/test shows its result every time, also a pass after a failure in the same session, and the mended mood."""

import shutil
import sys
from pathlib import Path

import pytest

from anka.cli.ui.palette import LOOK
from tests.unit.test_console import console_shell  # noqa: F401

CHECK = (
    "const ok = require('fs').readFileSync('value.txt','utf8').trim() === 'ok';\n"
    "console.log(ok ? 'check passes' : 'check fails');\n"
    "process.exit(ok ? 0 : 1);\n"
)


@pytest.fixture
def project_with_check(console_shell):  # noqa: F811
    if sys.platform == "win32":
        pytest.skip("only commands of Python run in the sandbox on Windows")
    if not shutil.which("npm"):
        pytest.skip("npm is not on this computer")
    project = Path.cwd()
    (project / "package.json").write_text(
        '{"name":"x","version":"1.0.0","scripts":{"test":"node check.js"}}\n', encoding="utf-8"
    )
    (project / "check.js").write_text(CHECK, encoding="utf-8")
    (project / "value.txt").write_text("bad\n", encoding="utf-8")
    return project


async def _run(console_shell, text):  # noqa: F811
    console_shell.console.file.seek(0)
    console_shell.console.file.truncate()
    await console_shell.handle(text)
    return console_shell.console.file.getvalue()


async def test_each_test_run_shows_its_result(console_shell, project_with_check):  # noqa: F811
    failed = await _run(console_shell, "/test")
    assert "Tests failed" in failed, failed
    (project_with_check / "value.txt").write_text("ok\n", encoding="utf-8")
    passed = await _run(console_shell, "/test")
    assert "Tests passed" in passed, passed
    (project_with_check / "value.txt").write_text("bad\n", encoding="utf-8")
    again = await _run(console_shell, "/test")
    assert "Tests failed" in again, again


async def test_a_pass_after_a_failure_says_mended_with_moods_on(
    console_shell,
    project_with_check,
    monkeypatch,  # noqa: F811
):
    monkeypatch.setattr(LOOK, "moods", True)
    await _run(console_shell, "/test")
    (project_with_check / "value.txt").write_text("ok\n", encoding="utf-8")
    passed = await _run(console_shell, "/test")
    assert "Mended: the check passes again." in passed, passed
