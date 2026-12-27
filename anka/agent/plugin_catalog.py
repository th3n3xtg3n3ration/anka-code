# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Lists of plugins that the user names, read from files on this computer.

Anka keeps no list of its own on a server. A list is a JSON file the user adds with
``anka plugin catalog add``; its entries are shown, and one is installed only after the user's
yes, through the same review as any plugin. Entries whose source is known to be bad are never
shown or installed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Tuple

from anka.agent import known_bad
from anka.workspace import atomic_write, config_root

STORE = "plugin-catalogs.json"
# The example plugins that ship with Anka; a "bundled:NAME" source is one of their folders.
BUNDLED = Path(__file__).resolve().parent / "starter_plugins" / "catalog.json"
MAX_BYTES = 256 * 1024
MAX_ENTRIES = 500
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


@dataclass(frozen=True)
class Entry:
    name: str
    description: str
    source: str
    ref: str
    catalog: str


def _store() -> List[str]:
    try:
        data = json.loads((config_root() / STORE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [item for item in data if isinstance(item, str)] if isinstance(data, list) else []


def catalogs() -> List[Path]:
    return [Path(item) for item in _store()]


def add(path: Path) -> int:
    """Keep a list file the user named; returns how many plugins it lists. Nothing is kept
    when the file cannot be read as a list."""
    resolved = path.resolve()
    entries, problems = parse(resolved.read_bytes(), str(resolved))
    if not entries:
        raise ValueError("; ".join(problems) or "the list has no plugins")
    stored = _store()
    if str(resolved) not in stored:
        stored.append(str(resolved))
        config_root().mkdir(parents=True, exist_ok=True)
        atomic_write(config_root() / STORE, json.dumps(stored, indent=2).encode("utf-8"))
    return len(entries)


def entries() -> Tuple[List[Entry], List[str]]:
    """Every plugin in every list the user added, and what could not be read."""
    found: List[Entry] = []
    problems: List[str] = []
    seen = set()
    for path in [*([BUNDLED] if BUNDLED.is_file() else []), *catalogs()]:
        try:
            data = path.read_bytes()
        except OSError:
            problems.append(f"{path}: cannot be read")
            continue
        listed, more = parse(data, str(path))
        problems += more
        for entry in listed:
            # The list of known bad add-ons (anka/agent/known_bad.py) applies here too.
            if known_bad.found(entry.name, entry.source, {}):
                problems.append(f"{entry.name}: on the list of known bad add-ons; not shown")
                continue
            if entry.name in seen:
                problems.append(f"{entry.name}: listed twice; the first one is shown")
                continue
            seen.add(entry.name)
            found.append(entry)
    return found, problems


def parse(data: bytes, where: str) -> Tuple[List[Entry], List[str]]:
    if len(data) > MAX_BYTES:
        return [], [f"{where}: larger than {MAX_BYTES // 1024} KB"]
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return [], [f"{where}: not a JSON list of plugins"]
    items = document.get("plugins") if isinstance(document, dict) else None
    if not isinstance(items, list):
        return [], [f"{where}: needs an object with a plugins list"]
    entries: List[Entry] = []
    problems: List[str] = []
    for item in items[:MAX_ENTRIES]:
        entry, problem = _entry(item, where)
        if problem:
            problems.append(problem)
        elif entry is not None:
            entries.append(entry)
    return entries, problems


def _entry(item: Any, where: str) -> Tuple[Any, str]:
    if not isinstance(item, dict):
        return None, f"{where}: an entry is not an object"
    name, source = item.get("name"), item.get("source")
    if item.get("withdrawn") is True:
        return None, ""  # Withdrawn by its maker: not shown.
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return None, f"{where}: a name is not allowed"
    if not isinstance(source, str) or not source.strip():
        return None, f"{name}: no usable source; it is not shown"
    if source.startswith("bundled:"):
        if where != str(BUNDLED) or source[len("bundled:") :] != name:
            return None, f"{name}: a bundled source is only for Anka's own examples"
        source = str(BUNDLED.parent / name)
    ref = item.get("ref") if isinstance(item.get("ref"), str) else ""
    description = item.get("description") if isinstance(item.get("description"), str) else ""
    text = " ".join(description.split())[:300]
    return Entry(name, text, source.strip(), ref, where), ""
