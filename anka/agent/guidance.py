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
from typing import Callable, List, Optional
from urllib.parse import urlsplit

from anka.agent.sources import MAX_PAGE_CHARS, SourceError, checked_url
from anka.agent.tools import _fetch
from anka.workspace import atomic_write, config_root

MAX_GUIDANCE = 5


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
        item = Guidance(url, current.accepted, fresh, time.time())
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
