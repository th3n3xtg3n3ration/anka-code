# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What changed in each release, read from CHANGELOG.md of the installed project.

Only a copy of Anka with its repository has that file. Elsewhere the command says so and names
the place where the notes are published, instead of showing an old copy.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from anka.cli.language import t

PUBLISHED = "https://github.com/th3n3xtg3n3ration/anka-code/blob/main/CHANGELOG.md"
# An installed copy carries the changelog beside its guide (see setup.py); a repository has it at the root.
_INSTALLED = Path(__file__).resolve().parents[1] / "guide" / "CHANGELOG.md"
_REPOSITORY = Path(__file__).resolve().parents[2] / "CHANGELOG.md"
CHANGELOG = _INSTALLED if _INSTALLED.is_file() else _REPOSITORY
HEADING = re.compile(r"^## (\S+)")
VERSION = re.compile(r"^v?(\d+\.\d+\.\d+[0-9A-Za-z.+-]*)$")


def parse(text: str) -> Dict[str, List[str]]:
    """Each release heading maps to its lines, in the order of the file; unknown lines are kept."""
    releases: Dict[str, List[str]] = {}
    current: Optional[List[str]] = None
    for line in text.splitlines():
        match = HEADING.match(line)
        if match:
            current = releases.setdefault(match.group(1), [])
            continue
        if current is not None:
            current.append(line.rstrip())
    return {name: _trim(body) for name, body in releases.items()}


def _trim(lines: List[str]) -> List[str]:
    while lines and not lines[0].strip():
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return lines


def read(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def notes(version: str = "", path: Optional[Path] = None) -> Tuple[int, List[str]]:
    """Exit code and lines: the notes of one version, or of the newest one when none is named."""
    # Looked up at call time, so that a copy of the file can stand in for the real one.
    text = read(path or CHANGELOG)
    if text is None:
        return 1, [t("The release notes are not in this copy of Anka: {url}", url=PUBLISHED)]
    releases = parse(text)
    if not releases:
        return 1, [t("No release is listed in the changelog")]
    wanted = version.strip()
    if not wanted:
        name = next(iter(releases))  # The file lists the newest release first.
    else:
        match = VERSION.match(wanted)
        name = match.group(1) if match else wanted.lstrip("vV")
        if name not in releases and f"{name}.0" in releases:
            name = f"{name}.0"  # "0.38" is how people say 0.38.0.
        if name not in releases:
            known = ", ".join(list(releases)[:12])
            return 1, [
                t("No notes for version {version}. Listed: {known}", version=wanted, known=known)
            ]
    return 0, [f"Anka Code {name}", "", *releases[name]]
