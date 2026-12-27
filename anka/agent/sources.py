# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Web pages the user adds as searchable sources; kept on this computer, read as data.

A page is fetched only when the user says yes (the console asks); its text is kept in the
user's own folder, never in the project, and is searched as text. It is never put into the
model's instructions, and text in it can give no order.
"""

import json
import re
import time
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Callable, List, Optional
from urllib.parse import urlsplit

from anka.agent.tools import _fetch
from anka.workspace import atomic_write, config_root

MAX_PAGES = 10
MAX_PAGE_CHARS = 200_000
MAX_HITS = 30
MAX_LINE_CHARS = 200
# A page older than this is shown as old; it is read again only on the user's word.
OLD_AFTER_DAYS = 7
DAY = 86_400


@dataclass(frozen=True)
class Page:
    url: str
    day: float
    text: str


@dataclass(frozen=True)
class PageHit:
    url: str
    line: int
    text: str


class SourceError(ValueError):
    """A page that cannot be added or kept; the template is shown to the user."""

    def __init__(self, template: str, **values: object) -> None:
        super().__init__(template)
        self.template = template
        self.values = values


def checked_url(url: str) -> str:
    """Only plain web addresses with a host; no file, no user name and no password in them."""
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise SourceError("Give a web address that starts with https://")
    if parts.username or parts.password:
        raise SourceError("A web address with a user name or password is not kept")
    return url.strip()


class WebSources:
    """The pages of one project's sources, kept outside the project."""

    def __init__(self, root_path: Path, path: Optional[Path] = None) -> None:
        self.key = str(root_path.resolve())
        digest = sha256(self.key.encode()).hexdigest()[:16]
        self.path = path or config_root() / "sources" / f"{digest}.json"

    def all(self) -> List[Page]:
        if not self.path.is_file() or self.path.is_symlink():
            return []
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(stored, dict) or stored.get("project") != self.key:
            return []
        found = []
        for item in stored.get("pages", []):
            if isinstance(item, dict) and isinstance(item.get("url"), str):
                text = item.get("text") if isinstance(item.get("text"), str) else ""
                day = item.get("day") if isinstance(item.get("day"), (int, float)) else 0
                found.append(Page(item["url"], float(day), text))
        return found

    def add(self, url: str, fetch: Optional[Callable[[str, str], str]] = None) -> Page:
        """Fetch the page once and keep its text. The caller has asked the user first."""
        url = checked_url(url)
        known = self.all()
        if any(page.url == url for page in known):
            raise SourceError("That page is kept already")
        if len(known) >= MAX_PAGES:
            raise SourceError(
                "There are {limit} pages already, and that is the most", limit=MAX_PAGES
            )
        page = self._fetched(url, fetch)
        self._save([*known, page])
        return page

    def refresh(self, url: str, fetch: Optional[Callable[[str, str], str]] = None) -> Page:
        """Read a kept page again; the same address, a new text and day."""
        known = self.all()
        if not any(page.url == url for page in known):
            raise SourceError("There is no such page")
        page = self._fetched(url, fetch)
        self._save([page if item.url == url else item for item in known])
        return page

    def remove(self, url: str) -> None:
        known = self.all()
        if not any(page.url == url for page in known):
            raise SourceError("There is no such page")
        self._save([page for page in known if page.url != url])

    def is_old(self, page: Page, now: Optional[float] = None) -> bool:
        return (now or time.time()) - page.day > OLD_AFTER_DAYS * DAY

    def search(self, words: str) -> List[PageHit]:
        """Lines of the kept pages that hold every word; the pages are never fetched here."""
        needles = [word.casefold() for word in words.split() if word]
        if not needles:
            return []
        hits: List[PageHit] = []
        for page in self.all():
            for number, line in enumerate(page.text.splitlines(), start=1):
                if all(needle in line.casefold() for needle in needles):
                    hits.append(PageHit(page.url, number, line.strip()[:MAX_LINE_CHARS]))
                    if len(hits) >= MAX_HITS:
                        return hits
        return hits

    def _fetched(self, url: str, fetch: Optional[Callable[[str, str], str]]) -> Page:
        host = urlsplit(url).netloc
        # Looked up when used, so that a test can put a stand-in in its place.
        reader = fetch or _fetch
        try:
            text = reader(url, host)
        except Exception as exc:  # The page is not kept; the reason is shown.
            raise SourceError(
                "The page could not be read: {reason}", reason=str(exc)[:120]
            ) from exc
        text = re.sub(r"[ \t]+\n", "\n", text)[:MAX_PAGE_CHARS]
        return Page(url, time.time(), text)

    def _save(self, pages: List[Page]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        items = [{"url": p.url, "day": p.day, "text": p.text} for p in pages]
        document = {"project": self.key, "pages": items}
        atomic_write(self.path, json.dumps(document, indent=2, ensure_ascii=False).encode("utf-8"))
