# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""On Windows, a program that lies in the project must not run in place of the real one."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROBE = (
    "import os, subprocess, sys\n"
    "if sys.argv[1] == 'anka': import anka\n"
    "try:\n"
    "    subprocess.run(['anka-probe'], capture_output=True)\n"
    "    print('ran')\n"
    "except FileNotFoundError:\n"
    "    print('not found')\n"
)


@pytest.mark.skipif(os.name != "nt", reason="only Windows looks in the current folder first")
def test_a_program_in_the_project_is_not_found(tmp_path):
    whoami = Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe"
    shutil.copy(whoami, tmp_path / "anka-probe.exe")
    env = {k: v for k, v in os.environ.items() if k != "NODEFAULTCURRENTDIRECTORYINEXEPATH"}
    env["PYTHONPATH"] = str(Path(__file__).parents[2])

    def run(kind):
        command = [sys.executable, "-c", PROBE, kind]
        done = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True)
        return done.stdout.strip()

    assert run("plain") == "ran"  # Otherwise this test would prove nothing.
    assert run("anka") == "not found"
