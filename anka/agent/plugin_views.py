# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Pages, panels and commands a plugin brings as data: a JSON file and HTML files, never code.

`views.json` at the plugin's top names them; a page is an HTML file in `pages/`. A page is shown
in the browser like an answer's page (anka/agent/answer_page.py): scripts only, no network. A
panel is a list of lines. A command is a prompt with `{text}` in it: it is filled in for the user
and never sent. Nothing here runs a file of the plugin, and a bad item is left out with a reason.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from anka.agent.answer_page import MAX_PAGE_CHARS
from anka.workspace import stays_inside

VIEWS_FILE = "views.json"
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
PAGE_FILE = re.compile(r"pages/([a-z0-9][a-z0-9-]{0,39})\.html")
MAX_ITEMS = 12  # Per kind: more are left out, and the install says so.
MAX_ROWS = 20
MAX_TEXT = 300
MAX_PROMPT = 1000
MAX_BYTES = 200_000


@dataclass(frozen=True)
class Page:
    plugin: str
    name: str
    title: str
    file: str  # Relative to the plugin's folder, such as pages/counter.html.


@dataclass(frozen=True)
class Panel:
    plugin: str
    name: str
    title: str
    rows: Tuple[Tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Command:
    plugin: str
    name: str
    title: str
    prompt: str


@dataclass(frozen=True)
class Views:
    pages: Tuple[Page, ...] = ()
    panels: Tuple[Panel, ...] = ()
    commands: Tuple[Command, ...] = ()
    problems: Tuple[str, ...] = field(default=())

    def shows(self) -> Tuple[str, ...]:
        """What the install lists before the user says yes: one short item each."""
        return tuple(
            [f"page {p.name}" for p in self.pages]
            + [f"panel {p.name}" for p in self.panels]
            + [f"command {c.name}" for c in self.commands]
        )


def _text(value: object, limit: int = MAX_TEXT) -> Optional[str]:
    """One line of printable text, at most ``limit`` characters; None for anything else."""
    if not isinstance(value, str) or len(value) > limit:
        return None
    clean = " ".join(value.split())
    return clean if clean and clean.isprintable() else None


def _items(data: Dict[str, object], key: str, problems: List[str]) -> List[object]:
    found = data.get(key, [])
    if not isinstance(found, list):
        problems.append(f"{key}: not a list")
        return []
    if len(found) > MAX_ITEMS:
        problems.append(f"{key}: {len(found) - MAX_ITEMS} left out")
    return found[:MAX_ITEMS]


def parse(plugin: str, data: bytes) -> Views:
    """The views of a plugin from its views.json; empty when there is none or it cannot be read."""
    if not data:
        return Views()
    if len(data) > MAX_BYTES:
        return Views(problems=(f"{VIEWS_FILE}: too large",))
    try:
        fields = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return Views(problems=(f"{VIEWS_FILE}: cannot be read",))
    if not isinstance(fields, dict):
        return Views(problems=(f"{VIEWS_FILE}: cannot be read",))
    problems: List[str] = []
    pages, panels, commands = [], [], []
    seen: Dict[str, set] = {"pages": set(), "panels": set(), "commands": set()}

    def fresh(kind: str, name: object) -> bool:
        if not isinstance(name, str) or not NAME.fullmatch(name) or name in seen[kind]:
            problems.append(f"{kind[:-1]} {str(name)[:40]!r}: name not allowed or repeated")
            return False
        seen[kind].add(name)
        return True

    for item in _items(fields, "pages", problems):
        if not isinstance(item, dict) or not fresh("pages", item.get("name")):
            continue
        title, file = _text(item.get("title")), item.get("file")
        match = PAGE_FILE.fullmatch(file) if isinstance(file, str) else None
        if title is None or match is None or match.group(1) != item["name"]:
            problems.append(f"page {item['name']}: needs a title and pages/NAME.html")
            continue
        pages.append(Page(plugin, item["name"], title, file))
    for item in _items(fields, "panels", problems):
        if not isinstance(item, dict) or not fresh("panels", item.get("name")):
            continue
        title = _text(item.get("title"))
        rows = _rows(item.get("rows"))
        if title is None or rows is None:
            problems.append(f"panel {item['name']}: needs a title and rows of label and text")
            continue
        panels.append(Panel(plugin, item["name"], title, rows))
    for item in _items(fields, "commands", problems):
        if not isinstance(item, dict) or not fresh("commands", item.get("name")):
            continue
        title, prompt = _text(item.get("title")), item.get("prompt")
        if title is None or not _prompt_ok(prompt):
            problems.append(f"command {item['name']}: needs a title and a prompt with {{text}}")
            continue
        commands.append(Command(plugin, item["name"], title, prompt))
    return Views(tuple(pages), tuple(panels), tuple(commands), tuple(problems))


def _rows(value: object) -> Optional[Tuple[Tuple[str, str], ...]]:
    if not isinstance(value, list) or len(value) > MAX_ROWS:
        return None
    rows = []
    for row in value:
        if not isinstance(row, dict):
            return None
        label, text = _text(row.get("label"), 80), _text(row.get("text"))
        if label is None or text is None:
            return None
        rows.append((label, text))
    return tuple(rows)


def _prompt_ok(prompt: object) -> bool:
    """A prompt is plain text with at most one {text} place: nothing else in braces."""
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT:
        return False
    if prompt.count("{text}") != 1:
        return False
    return "{" not in prompt.replace("{text}", "") and "}" not in prompt.replace("{text}", "")


def filled(command: Command, text: str) -> str:
    """The prompt with the user's words in its place; it is shown, never sent by Anka."""
    words = " ".join(str(text).split())[:MAX_PROMPT]
    return command.prompt.replace("{text}", words)


def read(folder: Path, plugin: str) -> Views:
    """The views of an installed plugin's folder; a missing views file is no views."""
    path = folder / VIEWS_FILE
    try:
        data = path.read_bytes() if path.is_file() else b""
    except OSError:
        return Views(problems=(f"{VIEWS_FILE}: cannot be read",))
    return parse(plugin, data)


def page_html(folder: Path, page: Page) -> str:
    """The page's HTML from the plugin's folder; empty when it is missing, too large or outside."""
    target = folder / page.file
    if not stays_inside(folder, target) or not target.is_file():
        return ""
    try:
        if target.stat().st_size > MAX_PAGE_CHARS * 4:
            return ""
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    return text if len(text) <= MAX_PAGE_CHARS else ""
