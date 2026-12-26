# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Which files use another one, judged by their import lines."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from typing import Dict, List, Mapping, Optional, Pattern, Sequence, Set, Tuple

SCRIPTS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}
MAX_SCANNED = 20_000
MAX_SCANNED_BYTES = 500_000
PYTHON_IMPORT = re.compile(r"^[ \t]*(?:from|import)\b[^\n(]*(?:\([^)]*\))?", re.MULTILINE)


def users_of(relative: str, files: Sequence[str], root_path: Path) -> List[str]:
    """Return the files that seem to import this one."""
    pattern, endings = _pattern(relative)
    if pattern is None:
        return []
    found = []
    candidates = [name for name in files if name != relative and Path(name).suffix in endings]
    for name in candidates[:MAX_SCANNED]:
        path = root_path / name
        try:
            if path.stat().st_size > MAX_SCANNED_BYTES:
                continue
            if pattern.search(path.read_text(encoding="utf-8", errors="replace")):
                found.append(name)
        except OSError:
            continue
    return found


def import_lines(
    files: Sequence[str], root_path: Path, contents: Mapping[str, Optional[bytes]]
) -> Dict[str, str]:
    """Return the imports of Python files, for asking about many files in a row.

    ``contents`` replaces what is on disk.
    """
    found = {}
    for name in [name for name in files if name.endswith(".py")][:MAX_SCANNED]:
        path = root_path / name
        try:
            if name not in contents and path.stat().st_size > MAX_SCANNED_BYTES:
                continue
            data = contents[name] if name in contents else path.read_bytes()
        except OSError:
            continue
        text = (data or b"").decode("utf-8", errors="replace").replace("\r\n", "\n")
        found[name] = "\n".join(PYTHON_IMPORT.findall(text))
    return found


def users_among(relative: str, lines: Mapping[str, str]) -> List[str]:
    """Return the Python files that seem to import this one, given their import lines."""
    pattern, endings = _pattern(relative)
    if pattern is None or ".py" not in endings:
        return []
    return [name for name, text in lines.items() if name != relative and pattern.search(text)]


def _pattern(relative: str) -> Tuple[Optional[Pattern[str]], Set[str]]:
    path = PurePosixPath(relative)
    package = path.stem in {"__init__", "index"}
    name = re.escape(path.parent.name if package else path.stem)
    if not name:
        return None, set()
    if path.suffix == ".py":
        parent = path.parent.parent.name if package else path.parent.name
        # "from x.name import", "from x import name", or "import x.name"
        near = rf"(?:\.|\b{re.escape(parent)})" if parent and parent != "src" else r"\.*"
        return (
            re.compile(
                rf"^[ \t]*(?:from[ \t]+(?:\S*\.)?{name}[ \t]+import\b"
                rf"|from[ \t]+\S*{near}[ \t]+import\b[ \t]*(?:\([^)]*|[^\n#(]*)\b{name}\b"
                rf"|import[ \t]+[^\n#]*\b{name}\b)",
                re.MULTILINE,
            ),
            {".py"},
        )
    if path.suffix in SCRIPTS:
        ending = r"(?:\.\w+)?" if not package else r"(?:/index(?:\.\w+)?)?"
        return (
            re.compile(rf"(?:from|import|require)[ \t(]*['\"][^'\"\n]*/{name}{ending}['\"]"),
            SCRIPTS,
        )
    return None, set()
