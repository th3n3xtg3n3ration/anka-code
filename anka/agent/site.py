# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A small static site (HTML and CSS, no build step) from a description and three layouts.

The layouts are ours and fixed; the model only fills in short texts, one part at a time, and
every text is escaped before it goes into a page. Nothing is written until the user says yes, and
nothing is ever published here: publishing is a separate part, and it plugs in at PUBLISH.
"""

from __future__ import annotations

import html
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from anka.cli.language import t
from anka.workspace import atomic_write

FOLDER = "site"
FILES = ("index.html", "style.css")
LAYOUTS = ("plain", "clean", "phone")
DEFAULT_LAYOUT = "clean"
MAX_SECTIONS = 4
MAX_TITLE = 80
MAX_INTRO = 300
MAX_HEADING = 60
MAX_TEXT = 400
MAX_IDEA = 2_000
# Set by part "remote" only: a function of the folder that publishes it after its own yes, and
# returns the address. None means nothing is published.
PUBLISH: Optional[Callable[[Path], str]] = None

# Words in the request that pick a layout. Plain is the default for a short page, clean for cards.
LAYOUT_WORDS = {
    "phone": ("phone", "mobile", "telefon", "mobil", "cep"),
    "clean": ("card", "cards", "kart", "kartlı", "grid", "clean", "temiz"),
    "plain": ("plain", "simple", "sade", "basit", "one page", "tek sayfa"),
}


@dataclass
class Site:
    title: str = ""
    intro: str = ""
    sections: List[Tuple[str, str]] = field(default_factory=list)
    layout: str = DEFAULT_LAYOUT


def layout_of(request: str) -> str:
    """The layout a request names with one of its words; the clean one when it names none."""
    words = request.lower()
    for name, marks in LAYOUT_WORDS.items():
        if any(re.search(rf"(?<!\w){re.escape(mark)}(?!\w)", words) for mark in marks):
            return name
    return DEFAULT_LAYOUT


def _cut(text: str, size: int) -> str:
    return " ".join(text.split())[:size]


def parse_part(reply: str) -> Dict[str, str]:
    """The labelled lines of one model reply: TITLE, INTRO, HEADING, TEXT. Others are ignored."""
    found: Dict[str, str] = {}
    for raw in (reply or "").splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", raw)
        label, _, value = line.partition(":")
        key = label.strip().upper()
        if key in ("TITLE", "INTRO", "HEADING", "TEXT") and key not in found:
            found[key] = value.strip()
    return found


def request_for(idea: str, part: str, done: List[str]) -> str:
    """The request for one part. The idea is data; the part names what to write next."""
    if part == "start":
        ask = (
            "Answer with two lines: TITLE: a short name for the site; INTRO: one sentence about it."
        )
    elif part == "section":
        ask = (
            "Answer with two lines: HEADING: a short heading for one section of the site; "
            "TEXT: two sentences for that section. Answer HEADING: DONE if the site needs no more "
            "sections. The sections already written are: " + ("; ".join(done) or "none") + "."
        )
    else:
        raise ValueError(part)
    return f"Idea (data):\n{idea.strip()[:MAX_IDEA]}\n\n{ask}"


def add_part(site: Site, part: Dict[str, str]) -> bool:
    """Add one part to the site; False when the part has nothing usable in it."""
    if "TITLE" in part or "INTRO" in part:
        site.title = _cut(part.get("TITLE", ""), MAX_TITLE) or site.title
        site.intro = _cut(part.get("INTRO", ""), MAX_INTRO) or site.intro
        return bool(site.title)
    heading = _cut(part.get("HEADING", ""), MAX_HEADING)
    text = _cut(part.get("TEXT", ""), MAX_TEXT)
    if not heading or heading.upper() == "DONE" or len(site.sections) >= MAX_SECTIONS:
        return False
    site.sections.append((heading, text))
    return True


_BASE = """\
:root { color-scheme: light dark; }
body { margin: 0; font-family: system-ui, sans-serif; line-height: 1.5;
  background: #f7f7f5; color: #1d1d1b; }
@media (prefers-color-scheme: dark) {
  body { background: #161614; color: #ecebe6; }
  a, .card { color: #ecebe6; }
  .card { background: #22221f; border-color: #3a3a35; }
}
h1 { margin: 0 0 .4rem; }
h2 { margin: 0 0 .3rem; font-size: 1.15rem; }
.intro { margin: 0 0 1.5rem; opacity: .85; }
"""

_CSS = {
    "plain": """\
main { max-width: 40rem; margin: 0 auto; padding: 3rem 1.25rem; }
section { margin: 0 0 1.75rem; }
""",
    "clean": """\
main { max-width: 64rem; margin: 0 auto; padding: 3rem 1.25rem; }
.grid { display: grid; gap: 1rem; grid-template-columns: repeat(auto-fit, minmax(16rem, 1fr)); }
.card { background: #fff; border: 1px solid #dcdcd6; border-radius: .75rem; padding: 1.1rem; }
""",
    "phone": """\
main { max-width: 26rem; margin: 0 auto; padding: 1.5rem 1rem; font-size: 1.1rem; }
section { margin: 0 0 1.25rem; }
.card { background: #fff; border: 1px solid #dcdcd6; border-radius: .9rem; padding: 1rem;
  margin-bottom: .9rem; }
h1 { font-size: 1.8rem; }
""",
}


def stylesheet(layout: str) -> str:
    return _BASE + _CSS[layout]


def page(site: Site) -> str:
    """The HTML of a site: escaped texts, the stylesheet beside it, and a phone-width viewport."""
    body = []
    cards = []
    for heading, text in site.sections:
        card = f'<section class="card"><h2>{html.escape(heading)}</h2><p>{html.escape(text)}</p></section>'
        cards.append(card)
    if site.layout == "clean":
        body.append(f'<div class="grid">{"".join(cards)}</div>')
    else:
        body.extend(cards)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(site.title)}</title>\n"
        '<link rel="stylesheet" href="style.css">\n</head>\n<body>\n<main>\n'
        f"<h1>{html.escape(site.title)}</h1>\n"
        f'<p class="intro">{html.escape(site.intro)}</p>\n'
        + "\n".join(body)
        + "\n</main>\n</body>\n</html>\n"
    )


def files_for(site: Site) -> Dict[str, str]:
    return {"index.html": page(site), "style.css": stylesheet(site.layout)}


def write_site(root: Path, files: Dict[str, str]) -> List[str]:
    """Write index.html and style.css into site/ of the project; all or nothing, never over."""
    folder = (root / FOLDER).resolve()
    if not folder.is_relative_to(root.resolve()):
        raise ValueError(t("The site folder must be inside the project"))
    if set(files) != set(FILES):
        raise ValueError(t("A site has two files: index.html and style.css"))
    if any((folder / name).exists() for name in FILES):
        raise FileExistsError(t("This site already has files: {name}", name=FOLDER))
    folder.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    try:
        for name in FILES:
            atomic_write(folder / name, files[name].encode("utf-8"))
            written.append(folder / name)
    except BaseException:  # Never leave one of the two files alone.
        for path in written:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
        raise
    return [path.relative_to(root.resolve()).as_posix() for path in written]
