# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Commands that start this same Anka, or a part of it, as another process inside any project.

"python -m" and "python -c" look for modules in the folder they start in, which is the project: a
file named json.py there would run as part of Anka, outside the sandbox. So that folder is taken
off the path before anything else is imported.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List

SAFE_PATH = "import sys; sys.path[:] = [item for item in sys.path if item not in ('', '.')]; "
LAUNCH = (
    SAFE_PATH + "sys.path.append(sys.argv.pop(1)); from anka.cli.main import main; "
    "sys.argv[0] = 'anka'; main()"
)
MODULE = (
    SAFE_PATH + "sys.path.append(sys.argv.pop(1)); name = sys.argv.pop(1); import runpy; "
    "runpy.run_module(name, run_name='__main__', alter_sys=True)"
)
HOME = str(Path(__file__).resolve().parents[1])


def anka_command(*arguments: str) -> List[str]:
    """This same Anka as another process, safe to start inside any project."""
    return [sys.executable, "-c", LAUNCH, HOME, *arguments]


def module_command(name: str, *arguments: str) -> List[str]:
    """One module of Anka as a program, as "python -m" would run it, but not the project's files."""
    return [sys.executable, "-c", MODULE, HOME, name, *arguments]
