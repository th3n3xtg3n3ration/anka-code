# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Copies the usage guide, the list of known limits and the changelog into the built package.

The files stay where they are in docs/; the copy is made only in the build folder, so that
`anka help` and `anka_help` work from an installed copy too. Everything else is in pyproject.toml.
"""

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

GUIDE = ("usage.md", "limits.md")
ROOT = Path(__file__).resolve().parent
# The release notes that `anka changes` reads, copied beside the guide.
CHANGES = "CHANGELOG.md"


class BuildWithGuide(build_py):
    def run(self) -> None:
        super().run()
        target = Path(self.build_lib) / "anka" / "guide"
        target.mkdir(parents=True, exist_ok=True)
        for name in GUIDE:
            shutil.copyfile(ROOT / "docs" / name, target / name)
        shutil.copyfile(ROOT / CHANGES, target / CHANGES)


setup(cmdclass={"build_py": BuildWithGuide})
