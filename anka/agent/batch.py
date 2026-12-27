# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain references between the calls of one read_batch: "$1.paths", filters, no code.

An item may say "each": "$N.paths" to run its tool once for every path that call N of the same
batch found (a search's files, or a listing). Its "filter" keeps paths that contain a text,
and the first "limit" of them. Its arguments may use "$item" as a whole value for the path.
A last call may be edit_files, the one change of the batch: with "each" its one entry is written
for every path, so one question shows the whole change.
Nothing here evaluates an expression: a reference is only ever read as this shape.
"""

import re
from typing import Any, Dict, List, Optional, Sequence

REFERENCE = re.compile(r"^\$(\d+)\.paths$")
SEARCH_LINE = re.compile(r"^([^\s:][^:\n]*):\d+: ")  # path:line: text, as search prints it.
MAX_LIMIT = 10
MAX_EDIT_FILES = 20  # Files one edit_files step of a batch may change.


def paths_of(tool: str, text: str) -> List[str]:
    """The paths a result names: those of a search or of a listing; none for other tools."""
    found: List[str] = []
    for line in text.splitlines():
        if tool == "search":
            match = SEARCH_LINE.match(line)
            name = match.group(1) if match else None
        elif tool == "list_files":
            name = line.strip() or None
            if name and (name.startswith("[") or name.endswith(":") or " " in name):
                name = None  # Headings and notes of a listing are not paths.
        else:
            name = None
        if name and name not in found:
            found.append(name)
    return found


def reference_of(value: Any) -> Optional[int]:
    """The item number of a "$N.paths" reference, or None when the value is not one."""
    if not isinstance(value, str):
        return None
    match = REFERENCE.match(value.strip())
    return int(match.group(1)) if match else None


def check_filter(value: Any) -> Dict[str, Any]:
    """A filter as the batch may use it: contains (text) and limit (a number up to ten)."""
    if value is None:
        return {}
    if not isinstance(value, dict) or set(value) - {"contains", "limit"}:
        raise ValueError("filter takes only contains and limit")
    contains, limit = value.get("contains"), value.get("limit")
    if contains is not None and (not isinstance(contains, str) or len(contains) > 200):
        raise ValueError("filter contains must be a short text")
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT
    ):
        raise ValueError(f"filter limit must be a number from 1 to {MAX_LIMIT}")
    return {"contains": contains, "limit": limit}


def apply_filter(paths: Sequence[str], filt: Dict[str, Any]) -> List[str]:
    kept = [item for item in paths if not filt.get("contains") or filt["contains"] in item]
    limit = filt.get("limit")
    return list(kept[:limit] if limit else kept)


def expand(value: Any, path: str) -> Any:
    """A copy of a value with each "$item" string, at any depth, replaced by one path."""
    if value == "$item":
        return path
    if isinstance(value, dict):
        return {key: expand(item, path) for key, item in value.items()}
    if isinstance(value, list):
        return [expand(item, path) for item in value]
    return value


def arguments_for(arguments: Dict[str, Any], path: str) -> Dict[str, Any]:
    """The arguments with "$item" replaced by one path, wherever it stands."""
    return {key: expand(value, path) for key, value in arguments.items()}
