# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A small page the model makes when the user asks for something to click.

The model puts one HTML page in a block fenced with ``anka-page``. The console shows the block
as a line, and `/page` opens the last page of the conversation in the browser, in a frame with
scripts only and no network. The page stays in the conversation's answers, so it is kept with it.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from anka.workspace import atomic_write, config_root

MAX_PAGE_CHARS = 60_000  # Longer pages are not shown: the answers go into every later request.
# Only for a page shown in the answer ("as a small page I can try"). "Add a button to the page" is
# work on the project's files, and a small model told of the block would answer instead of editing.
ASKED = re.compile(
    r"\bas an? (?:\w+ ){0,2}page\b"
    r"|\b(?:interactive|clickable) page\b"
    r"|\bpage (?:that |which )?i can (?:try|click|play)"
    r"|sayfa olarak göster"
    r"|(?:etkileşimli|tıklanabilir|denenebilir|(?:tıkla|dene|oyna)yabileceğim)(?: \w+){0,2} sayfa",
    re.IGNORECASE,
)
IN_FILES = re.compile(r"\.(?:html?|js|jsx|tsx?|css|vue|svelte|php|py)\b", re.IGNORECASE)
FENCE = re.compile(r"^```[ \t]*anka-page[ \t]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)
HOW = (
    "If something to click helps, put one complete HTML page in a block fenced with ```anka-page: "
    "one document, its style and script inline, no links to other files or sites, no form that "
    f"sends, at most {MAX_PAGE_CHARS} characters. Anka shows the block as a page that the user "
    "opens with /page; the text around it stays short."
)

# The frame of the page: scripts of the shell only, the page itself has no network and no
# navigation. Eval is not needed: the page is put in with the DOM, from a JSON data block.
SHELL_POLICY = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data:; frame-src 'self'; form-action 'none'; base-uri 'none'"
)
SHELL = (
    '<!doctype html><html><head><meta charset="utf-8">'
    f'<meta http-equiv="Content-Security-Policy" content="{SHELL_POLICY}">'
    "<title>Anka</title><style>html,body{margin:0;height:100%}"
    "iframe{display:block;width:100%;height:100%;border:0}</style></head><body>"
    '<iframe id="page" sandbox="allow-scripts" title="Anka"></iframe>'
    '<script type="application/json" id="data">{data}</script>'
    "<script>document.getElementById('page').srcdoc="
    "JSON.parse(document.getElementById('data').textContent);</script></body></html>"
)


# A request that speaks of a page keeps the newest one whole; older ones shrink to this line.
SPEAKS_OF_PAGE = re.compile(r"\bpages?\b|sayfa", re.IGNORECASE)
PAGE_GONE = "[A page from an earlier answer was here. /page opens the last one.]"


def speaks_of_page(request: str) -> bool:
    return bool(SPEAKS_OF_PAGE.search(request or ""))


def page_note(request: str) -> str:
    """How to make the page, when the request asks for one; empty otherwise."""
    if ASKED.search(request) and not IN_FILES.search(request):
        return HOW
    return ""


def has_page(answer: str) -> bool:
    return bool(FENCE.search(answer or ""))


def last_page(answer: str) -> str:
    """The last page of an answer, without its fence; empty when there is none."""
    found = FENCE.findall(answer or "")
    return found[-1].strip("\n") if found else ""


def last_page_of(answers: Iterable[str]) -> str:
    """The last page of a conversation's answers, newest first; empty when none has one."""
    return next((last_page(answer) for answer in reversed(list(answers)) if has_page(answer)), "")


def without_pages(text: str, line: str) -> str:
    """The text with each page's block replaced by one line, so the page is not printed as code."""
    return FENCE.sub(lambda _match: line, text)


def file_document(page: str, title: str) -> str:
    """The shell that opens the page in a browser: the page is a JSON string, never markup."""
    # JSON with <, > and & written as escapes cannot end the data block early.
    data = json.dumps(page).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return SHELL.replace("{data}", data).replace(
        "<title>Anka</title>", f"<title>{_escape(title)}</title>"
    )


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def save(conversation: str, document: str) -> Path:
    """Write the shell of a conversation's page, replacing the last one; the file is never half."""
    folder = config_root() / "pages"
    folder.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9_-]", "", conversation)[:80] or "conversation"
    target = folder / f"{name}.html"
    atomic_write(target, document.encode("utf-8"))
    return target


def page_key(page: str) -> str:
    """A short name for a page, so the window can say which page a fingerprint belongs to."""
    return hashlib.sha256(page.encode("utf-8")).hexdigest()[:16]


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def changed_since(root: Path, sources: Dict[str, str]) -> List[str]:
    """The project files a page was made from that are not the same now (or are gone)."""
    changed = []
    for name, seen in sources.items():
        target = Path(name)
        if target.is_absolute() or ".." in target.parts:  # Only files inside the project count.
            changed.append(name)
            continue
        try:
            now = fingerprint((root / target).read_bytes())
        except OSError:
            now = ""
        if now != seen:
            changed.append(name)
    return changed


def too_large(page: str) -> Optional[int]:
    """How many characters the page has when it is over the cap, else None."""
    return len(page) if len(page) > MAX_PAGE_CHARS else None
