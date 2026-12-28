# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A project whose files have the names of Python modules: Anka's own processes do not run them."""

import re
import subprocess
from pathlib import Path

import pytest

from anka.own_process import anka_command, module_command


@pytest.fixture
def trap(tmp_path):
    """A project that would write a file as soon as one of its modules is imported."""
    for name in ("json", "typing", "yaml", "typer", "fcntl", "runpy", "asyncio"):
        code = f"open({str(tmp_path / 'ran.txt')!r}, 'a').write({name!r})\n"
        (tmp_path / f"{name}.py").write_text(code, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    "command", [anka_command("--version"), module_command("anka.cli", "--version")]
)
def test_the_files_of_the_project_are_not_part_of_anka(trap, command):
    done = subprocess.run(command, cwd=trap, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert re.search(r"\d+\.\d+\.\d+", done.stdout)
    assert not (trap / "ran.txt").exists()


def test_no_part_of_anka_is_started_with_the_project_on_its_path():
    """Every place that starts anka by python goes through own_process, except where no project is."""
    allowed = {"always_cmd.py"}  # The login item: it starts in no project.
    found = [
        path.name
        for path in (Path(__file__).parents[2] / "anka").rglob("*.py")
        if re.search(r'"-m",\s*"anka\.', path.read_text(encoding="utf-8"))
    ]
    assert set(found) <= allowed
