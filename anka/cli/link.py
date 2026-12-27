# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""An anka:// link opens the console in a project, with the prompt filled in and never sent.

The link is text from outside, so it is read strictly: one kind of link, known parameters only,
a size limit, and no control characters. A folder that Anka has not used yet is opened only after
a yes in the terminal. The console shows where the link came from before the user does anything.
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Set
from urllib.parse import parse_qs, urlsplit

from anka.cli.language import t
from anka.workspace import config_root

SCHEME = "anka"
KIND = "open"
PARAMETERS = ("project", "prompt", "from")
MAX_URL = 8192
MAX_PROMPT = 4000
MAX_SOURCE = 80
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class LinkError(ValueError):
    """A link that Anka does not open; the text says why in plain words."""


@dataclass(frozen=True)
class Link:
    project: str  # An absolute folder path, as the link gives it.
    prompt: str  # Text for the composer. It is never sent by the link.
    source: str  # Where the link says it came from, shown to the user.


def parse(url: str) -> Link:
    """Read a link. Anything not on the list is refused, not guessed at."""
    if not isinstance(url, str) or len(url) > MAX_URL:
        raise LinkError(t("This link is too long or not text."))
    parts = urlsplit(url.strip())
    if parts.scheme.lower() != SCHEME or parts.netloc.lower() != KIND:
        raise LinkError(t("Anka only opens links such as anka://open?project=..."))
    query = parse_qs(parts.query, keep_blank_values=True, strict_parsing=False)
    if any(name not in PARAMETERS for name in query):
        raise LinkError(t("This link has a part that Anka does not know."))
    if any(len(values) != 1 for values in query.values()):
        raise LinkError(t("A part of this link is given twice."))
    values = {name: query[name][0] if name in query else "" for name in PARAMETERS}
    project = values["project"]
    if not project or "\x00" in project or not os.path.isabs(project):
        raise LinkError(t("The link must name a folder with its whole path."))
    prompt = _CONTROL.sub("", values["prompt"].replace("\r\n", "\n"))
    if len(prompt) > MAX_PROMPT:
        raise LinkError(t("The prompt in this link is too long."))
    source = " ".join(_CONTROL.sub(" ", values["from"]).split())[:MAX_SOURCE]
    return Link(project=project, prompt=prompt, source=source or t("a link"))


def known_projects() -> Set[Path]:
    """The folders Anka has used: those of its tasks and standing orders. It never creates a file."""
    found: Set[Path] = set()
    db = config_root() / "tasks.db"
    if db.exists():
        try:
            with sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True) as conn:
                rows = conn.execute("SELECT DISTINCT workspace FROM tasks").fetchall()
            found.update(Path(row[0]).resolve() for row in rows if row[0])
        except (sqlite3.Error, OSError):
            pass
    orders = config_root() / "standing.json"
    if orders.exists():
        from anka.cli import standing

        try:
            found.update(Path(order.folder).resolve() for order in standing.load(orders))
        except ValueError:
            pass
    return found


def choose_folder(
    link: Link,
    known: Set[Path],
    ask: Callable[[str], bool],
) -> Path:
    """The folder of the link: a known one, or one the user says yes to in the terminal."""
    target = Path(link.project).resolve()
    if not target.is_dir():
        raise LinkError(t("This folder is not on this computer: {path}", path=target))
    if target in known:
        return target
    if not ask(t("Open this folder, which Anka has not used yet: {path}?", path=target)):
        raise LinkError(t("Nothing was opened."))
    return target


def open_link(url: str, *, ask: Optional[Callable[[str], bool]] = None) -> Path:
    """Read the link, pick the folder, and start the console with the prompt in the composer."""
    from anka.cli.main import run_interactive_shell

    link = parse(url)
    if ask is None:
        ask = _ask_in_terminal
    folder = choose_folder(link, known_projects(), ask)
    print(
        t(
            "Link from {source}: the prompt is filled in, not sent. Press Enter to send it.",
            source=link.source,
        )
    )
    os.chdir(folder)
    run_interactive_shell(opening=link.prompt, send=False)
    return folder


def _ask_in_terminal(question: str) -> bool:
    if not sys.stdin.isatty():
        return False  # Nobody is there to say yes: the folder is not opened.
    import typer

    return typer.confirm(question, default=False)
