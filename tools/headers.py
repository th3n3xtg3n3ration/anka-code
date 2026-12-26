# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Put the copyright lines at the top of every code file that lacks them: python tools/headers.py"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent
LINES = ("Copyright 2026 The Anka Code Authors", "SPDX-License-Identifier: MIT")
# Kind of file -> what a comment line starts and ends with.
COMMENTS = {
    ".py": ("# ", ""),
    ".sh": ("# ", ""),
    ".js": ("// ", ""),
    ".css": ("/* ", " */"),
    ".html": ("<!-- ", " -->"),
}


def header(path: Path) -> str:
    start, end = COMMENTS[path.suffix]
    return "".join(f"{start}{line}{end}\n" for line in LINES)


def without_header(root: Path = ROOT) -> List[Path]:
    """The code files of the repository that do not say whose they are, near their top."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    paths = [root / name for name in listed.split("\0") if Path(name).suffix in COMMENTS]
    return [
        path
        for path in paths
        if path.is_file() and header(path) not in path.read_text(encoding="utf-8")[:400]
    ]


def add(path: Path) -> None:
    text = path.read_bytes().decode("utf-8")
    # Some first lines must stay first: how to start a script, and what kind of page it is.
    keep = 0
    if text.startswith("#!") or text.lower().startswith("<!doctype"):
        keep = text.index("\n") + 1
    path.write_bytes((text[:keep] + header(path) + text[keep:]).encode("utf-8"))


if __name__ == "__main__":
    for missing in without_header():
        add(missing)
        print(missing.relative_to(ROOT))
