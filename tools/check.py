# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The short check: formatting, lint, the docs, and the tests of what changed since main.

The whole suite is `pytest`; GitHub runs it for every push.
"""

import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List, Set

ROOT = Path(__file__).resolve().parent.parent
TESTS = "tests"
ALWAYS = ("tests/test_docs.py", "tests/unit/test_language.py")


def changed(base: str) -> Set[str]:
    """Files that differ from where this branch left ``base``, committed or not."""
    start = _git("merge-base", base, "HEAD").strip() or "HEAD"
    listed = _git("diff", "--name-only", start) + _git("ls-files", "--others", "--exclude-standard")
    return set(listed.split("\n")) - {""}


def tests_for(files: Iterable[str], root: Path = ROOT) -> List[str]:
    """The tests that changed, and those that import a changed module by name."""
    files = set(files)
    found = {path for path in files if path.startswith(TESTS) and _is_test(path)}
    modules = {
        path[:-3].replace("/", ".")
        for path in files
        if path.startswith("anka/") and path.endswith(".py") and not path.endswith("__init__.py")
    }
    if modules:
        for test in sorted((root / TESTS).rglob("test_*.py")):
            if modules & _imported(test.read_text(encoding="utf-8")):
                found.add(test.relative_to(root).as_posix())
    found.update(ALWAYS)
    return sorted(path for path in found if (root / path).is_file())


def _imported(text: str) -> Set[str]:
    names: Set[str] = set()
    for package, listed in re.findall(r"^\s*from (anka[\w.]*) import (\([^)]*\)|.*)", text, re.M):
        names.add(package)
        names.update(f"{package}.{name}" for name in re.findall(r"\w+", listed))
    names.update(re.findall(r"^\s*import (anka[\w.]*)", text, re.M))
    return names


def _is_test(path: str) -> bool:
    return Path(path).name.startswith("test_") and path.endswith(".py")


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False
    )
    return result.stdout if result.returncode == 0 else ""


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "main"
    tests = tests_for(changed(base))
    print(f"{len(tests)} test files", flush=True)
    steps = [
        ["ruff", "check", "."],
        ["ruff", "format", "--check", "."],
        ["pytest", "-q", "-x", *tests],
    ]
    # Every step runs, so that one round shows every problem.
    codes = [subprocess.run([sys.executable, "-m", *step], cwd=ROOT).returncode for step in steps]
    return int(any(codes))


if __name__ == "__main__":
    sys.exit(main())
