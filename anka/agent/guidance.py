# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Project guidance from web addresses: fetched once, and a text counts only after the user's yes.

A fetched text waits as a proposal. Only the text the user accepted is given to the model, under
its own heading, and it cannot override the user or the rules above. A change on the page
waits for the same yes; until then the accepted text stays.
"""

import json
import time
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Callable, List, Optional, Tuple
from urllib.parse import urlsplit

from anka.agent.sources import MAX_PAGE_CHARS, SourceError, checked_url
from anka.agent.tools import _fetch
from anka.cli.language import t
from anka.workspace import atomic_write, config_root

MAX_GUIDANCE = 5
# What all the accepted texts may hold together: five pages of the largest size.
MAX_GUIDANCE_CHARS = MAX_GUIDANCE * MAX_PAGE_CHARS
# Share of the model's window that the guidance may fill, in tokens (about four characters each).
GUIDANCE_SHARE = 0.25
CHARS_PER_TOKEN = 4
# Used when the window is not known yet; small enough for every model Anka runs with.
DEFAULT_WINDOW = 32_000
CUT = "[shortened: the rest of this guidance is not given to the model; the window is too small]"


def room_chars(window_tokens: int) -> int:
    """How many characters of guidance the model's window can take, at most the total limit."""
    window = window_tokens if window_tokens > 0 else DEFAULT_WINDOW
    return min(MAX_GUIDANCE_CHARS, int(window * CHARS_PER_TOKEN * GUIDANCE_SHARE))


def size_text(text: str) -> str:
    """The size of a text as the user reads it before a yes: characters and about tokens."""
    return t(
        "{count} characters, about {tokens} tokens",
        count=f"{len(text):,}",
        tokens=f"{len(text) // CHARS_PER_TOKEN:,}",
    )


def fitted(items: List["Guidance"], window_tokens: int) -> Tuple[List[Tuple[str, str]], List[str]]:
    """The accepted texts that fit the window, in the order kept, and the addresses cut short.

    A text cut short says so in the text; one with no room left is not given at all, and its
    address is returned so that the user can be told.
    """
    room = room_chars(window_tokens)
    given: List[Tuple[str, str]] = []
    cut: List[str] = []
    for item in items:
        text = item.accepted or ""
        if not text:
            continue
        if len(text) <= room:
            given.append((item.url, text))
            room -= len(text)
            continue
        cut.append(item.url)
        if room > 0:
            given.append((item.url, text[: room - len(CUT) - 1] + "\n" + CUT))
        room = 0
    return given, cut


@dataclass(frozen=True)
class Guidance:
    url: str
    accepted: Optional[str]  # What counts now; None until the user says yes once.
    proposed: Optional[str]  # The newest fetched text, waiting for a yes.
    day: float


class GuidanceStore:
    """The guidance of one project, kept in the user's own folder."""

    def __init__(self, root_path: Path, path: Optional[Path] = None) -> None:
        self.key = str(root_path.resolve())
        self.path = (
            path
            or config_root() / "guidance" / f"{sha256(self.key.encode()).hexdigest()[:16]}.json"
        )

    def all(self) -> List[Guidance]:
        if not self.path.is_file() or self.path.is_symlink():
            return []
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(stored, dict) or stored.get("project") != self.key:
            return []
        found = []
        for item in stored.get("items", []):
            if not isinstance(item, dict) or not isinstance(item.get("url"), str):
                continue
            accepted = item.get("accepted") if isinstance(item.get("accepted"), str) else None
            proposed = item.get("proposed") if isinstance(item.get("proposed"), str) else None
            day = float(item["day"]) if isinstance(item.get("day"), (int, float)) else 0.0
            found.append(Guidance(item["url"], accepted, proposed, day))
        return found

    def active(self) -> List[Guidance]:
        """Only what the user accepted; a proposal is never given to the model."""
        return [item for item in self.all() if item.accepted]

    def add(self, url: str, fetch: Optional[Callable[[str, str], str]] = None) -> Guidance:
        url = checked_url(url)
        known = self.all()
        if any(item.url == url for item in known):
            raise SourceError("That address is kept already")
        if len(known) >= MAX_GUIDANCE:
            raise SourceError(
                "There are {limit} addresses already, and that is the most", limit=MAX_GUIDANCE
            )
        item = Guidance(url, None, self._read(url, fetch), time.time())
        self._save([*known, item])
        return item

    def refresh(self, url: str, fetch: Optional[Callable[[str, str], str]] = None) -> Guidance:
        """Fetch again: a changed text waits as a proposal; the accepted one stays until a yes."""
        known = self.all()
        current = self._find(known, url)
        fresh = self._read(url, fetch)
        # The same text as the accepted one is no new proposal: nothing waits for a yes.
        proposed = None if fresh == current.accepted else fresh
        item = Guidance(url, current.accepted, proposed, time.time())
        self._save([item if other.url == url else other for other in known])
        return item

    def accept(self, url: str) -> Guidance:
        known = self.all()
        current = self._find(known, url)
        if current.proposed is None:
            raise SourceError("Nothing new is waiting for a yes for this address")
        item = Guidance(url, current.proposed, None, time.time())
        self._save([item if other.url == url else other for other in known])
        return item

    def remove(self, url: str) -> None:
        known = self.all()
        self._find(known, url)
        self._save([item for item in known if item.url != url])

    def _find(self, known: List[Guidance], url: str) -> Guidance:
        for item in known:
            if item.url == url:
                return item
        raise SourceError("There is no such address")

    def _read(self, url: str, fetch: Optional[Callable[[str, str], str]]) -> str:
        reader = fetch or _fetch
        try:
            text = reader(url, urlsplit(url).netloc)
        except Exception as exc:  # Nothing is kept; the reason is shown.
            raise SourceError(
                "The page could not be read: {reason}", reason=str(exc)[:120]
            ) from exc
        return text[:MAX_PAGE_CHARS]

    def _save(self, items: List[Guidance]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        document = {
            "project": self.key,
            "items": [
                {"url": i.url, "accepted": i.accepted, "proposed": i.proposed, "day": i.day}
                for i in items
            ],
        }
        atomic_write(self.path, json.dumps(document, indent=2, ensure_ascii=False).encode("utf-8"))
