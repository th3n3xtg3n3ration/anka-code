# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A readable preview of a Word or PowerPoint file, as one page of escaped HTML.

The file is read with the reader's own checks (anka/agent/office.py): a zip with a limit on its
parts and sizes, no password, no entities, no external relation followed, no macro read. Text is
escaped, and pictures are shown only when their bytes are a PNG, JPEG or GIF; they go in as data,
so nothing is fetched. The page has no script and asks the browser for no network.
"""

from __future__ import annotations

import base64
import html
import io
import re
import zipfile
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree

from anka.agent.office import (
    MAX_OFFICE_BYTES,
    NS,
    _check_package,
    _part,
    _relations,
    _tag,
)

MAX_PICTURE_BYTES = 4_000_000
MAX_PICTURES = 40
MAX_PICTURE_TOTAL = 20_000_000
MAX_BLOCKS = 3000
MAX_TABLE_ROWS = 200
MAX_TABLE_COLUMNS = 30
MAX_SLIDES = 300
MAX_TEXT = 4000  # One paragraph or cell, in characters.
PICTURE_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)
HEADING = re.compile(r"^heading\s*(\d)$", re.IGNORECASE)


class OfficeViewError(RuntimeError):
    """A file the preview does not show; the text says why in plain words."""


class _Pictures:
    """Pictures found in one file: checked, counted and limited."""

    def __init__(self, package: zipfile.ZipFile) -> None:
        self.package = package
        self.count = 0
        self.total = 0
        self.seen: Dict[str, Optional[str]] = {}

    def source(self, target: str) -> Optional[str]:
        if target in self.seen:
            return self.seen[target]
        found = self._load(target)
        self.seen[target] = found
        return found

    def _load(self, target: str) -> Optional[str]:
        if self.count >= MAX_PICTURES:
            return None
        try:
            info = self.package.getinfo(target)
        except KeyError:
            return None
        if info.file_size > MAX_PICTURE_BYTES:
            return None
        with self.package.open(info) as opened:
            data = opened.read(MAX_PICTURE_BYTES + 1)
        if len(data) > MAX_PICTURE_BYTES or self.total + len(data) > MAX_PICTURE_TOTAL:
            return None
        for magic, kind in PICTURE_MAGIC:
            if data.startswith(magic):
                self.count += 1
                self.total += len(data)
                return f"data:{kind};base64," + base64.b64encode(data).decode("ascii")
        return None  # Not a picture we show (an EMF or a WMF, for instance): left out.


def _flag(node: Optional[ElementTree.Element]) -> bool:
    if node is None:
        return False
    return node.get(f"{{{NS['w']}}}val", "true").lower() not in ("0", "false", "off")


def _clip(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + " ..."


def _word_runs(
    paragraph: ElementTree.Element, pictures: _Pictures, links: Dict[str, str]
) -> Tuple[List[Tuple[str, bool, bool]], List[str]]:
    runs: List[Tuple[str, bool, bool]] = []
    found: List[str] = []
    for run in paragraph.iter(f"{{{NS['w']}}}r"):
        props = run.find("w:rPr", NS)
        bold = _flag(props.find("w:b", NS)) if props is not None else False
        italic = _flag(props.find("w:i", NS)) if props is not None else False
        text = "".join(node.text or "" for node in run.iter(f"{{{NS['w']}}}t"))
        if text:
            runs.append((text, bold, italic))
    for blip in paragraph.iter(f"{{{NS['a']}}}blip"):
        target = links.get(blip.get(f"{{{NS['r']}}}embed", ""), "")
        source = pictures.source(target) if target.startswith("word/") else None
        if source:
            found.append(source)
    return runs, found


def _word(package: zipfile.ZipFile) -> List[Dict[str, Any]]:
    body = _part(package, "word/document.xml")
    if body is None:
        raise OfficeViewError("this Word file has no text")
    links = _relations(package, "word/document.xml")
    pictures = _Pictures(package)
    blocks: List[Dict[str, Any]] = []
    node = body.find("w:body", NS)
    for child in list(node if node is not None else body):
        if len(blocks) >= MAX_BLOCKS:
            blocks.append({"kind": "note", "text": "The rest of the document is left out."})
            break
        if _tag(child) == "p":
            style = child.find("w:pPr/w:pStyle", NS)
            name = style.get(f"{{{NS['w']}}}val", "") if style is not None else ""
            level = HEADING.match(name.replace(" ", ""))
            runs, found = _word_runs(child, pictures, links)
            if runs:
                if level or name.lower() == "title":
                    kind = "heading"
                    depth = int(level.group(1)) if level else 1
                    blocks.append({"kind": kind, "level": min(depth, 4), "runs": runs})
                elif child.find("w:pPr/w:numPr", NS) is not None:
                    blocks.append({"kind": "item", "runs": runs})
                else:
                    blocks.append({"kind": "para", "runs": runs})
            for source in found:
                blocks.append({"kind": "picture", "src": source})
        elif _tag(child) == "tbl":
            rows = []
            for row in child.findall("w:tr", NS)[:MAX_TABLE_ROWS]:
                cells = []
                for cell in row.findall("w:tc", NS)[:MAX_TABLE_COLUMNS]:
                    cells.append(
                        _clip(
                            " ".join(
                                "".join(
                                    node.text or "" for node in paragraph.iter(f"{{{NS['w']}}}t")
                                )
                                for paragraph in cell.findall("w:p", NS)
                            ).strip()
                        )
                    )
                rows.append(cells)
            blocks.append({"kind": "table", "rows": rows})
    return blocks


def _slide(package: zipfile.ZipFile, target: str, pictures: _Pictures) -> Dict[str, Any]:
    root = _part(package, target)
    links = _relations(package, target)
    title = ""
    lines: List[str] = []
    sources: List[str] = []
    if root is None:
        return {"title": title, "lines": lines, "pictures": sources}
    for shape in root.iter(f"{{{NS['p']}}}sp"):
        holder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
        is_title = holder is not None and holder.get("type", "") in ("title", "ctrTitle")
        texts = []
        for paragraph in shape.iter(f"{{{NS['a']}}}p"):
            text = "".join(node.text or "" for node in paragraph.iter(f"{{{NS['a']}}}t")).strip()
            if text:
                texts.append(_clip(text))
        if is_title and texts and not title:
            title = " ".join(texts)
        else:
            lines.extend(texts)
    for blip in root.iter(f"{{{NS['a']}}}blip"):
        source = pictures.source(links.get(blip.get(f"{{{NS['r']}}}embed", ""), ""))
        if source:
            sources.append(source)
    return {"title": title, "lines": lines[:200], "pictures": sources}


def _slides(package: zipfile.ZipFile) -> List[Dict[str, Any]]:
    presentation = _part(package, "ppt/presentation.xml")
    if presentation is None:
        raise OfficeViewError("this presentation has no slides")
    links = _relations(package, "ppt/presentation.xml")
    pictures = _Pictures(package)
    found = []
    listed = presentation.find("p:sldIdLst", NS)
    for slide in list(listed if listed is not None else [])[:MAX_SLIDES]:
        target = links.get(slide.get(f"{{{NS['r']}}}id", ""), "")
        if target.startswith("ppt/slides/"):
            found.append(_slide(package, target, pictures))
    return found


def build(raw: bytes, name: str, suffix: str) -> Dict[str, Any]:
    """The preview model of a file: blocks for Word, slides for PowerPoint."""
    if len(raw) > MAX_OFFICE_BYTES:
        raise OfficeViewError(f"{name} is larger than 50 MB")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as package:
            _check_package(package, name)
            if suffix == ".docx":
                return {"kind": "docx", "blocks": _word(package)}
            if suffix == ".pptx":
                return {"kind": "pptx", "slides": _slides(package)}
    except zipfile.BadZipFile as exc:
        raise OfficeViewError(f"{name} is not a zip package") from exc
    except RuntimeError as exc:  # The reader's own refusals: too many parts, a password, a macro.
        raise OfficeViewError(str(exc)) from exc
    except (KeyError, ValueError, OSError, EOFError, ElementTree.ParseError) as exc:
        raise OfficeViewError(f"{name} could not be read: {exc}") from exc
    raise OfficeViewError(f"{name} is not a Word or PowerPoint file")


STYLE = """
:root { color-scheme: light; --ink:#1b1518; --muted:#6b6066; --paper:#ffffff; --line:#e4dcd9; --head:#f4efed; }
@media (prefers-color-scheme: dark) { :root:not(.light) { color-scheme: dark; --ink:#f3eeec; --muted:#a79c9f; --paper:#17131a; --line:#3a3236; --head:#241e23; } }
:root.dark { color-scheme: dark; --ink:#f3eeec; --muted:#a79c9f; --paper:#17131a; --line:#3a3236; --head:#241e23; }
body { margin:0; padding:24px; background:var(--paper); color:var(--ink); font:15px/1.5 -apple-system,system-ui,sans-serif; }
.page { max-width:760px; margin:0 auto; }
.slide { border:1px solid var(--line); border-radius:10px; padding:18px 22px; margin:0 0 18px; }
.slide h2 { margin:0 0 10px; font-size:20px; }
.slide ul { margin:0; padding-left:20px; }
h1, h2, h3, h4 { line-height:1.25; }
p { margin:0 0 10px; white-space:pre-wrap; }
li { margin:0 0 4px; }
table { border-collapse:collapse; margin:0 0 14px; }
td { border:1px solid var(--line); padding:4px 8px; vertical-align:top; }
tr:first-child td { background:var(--head); font-weight:600; }
img { max-width:100%; display:block; margin:8px 0; border-radius:6px; }
.note { color:var(--muted); font-style:italic; }
"""


def _runs(runs: List[Tuple[str, bool, bool]]) -> str:
    out = []
    for text, bold, italic in runs:
        piece = html.escape(text)
        if italic:
            piece = f"<em>{piece}</em>"
        if bold:
            piece = f"<strong>{piece}</strong>"
        out.append(piece)
    return "".join(out)


def _picture(src: str) -> str:
    return f'<img src="{html.escape(src, quote=True)}" alt="">'


def render(model: Dict[str, Any], name: str, scheme: str = "system") -> str:
    """The page for the model. Everything from the file is escaped; the only images are data."""
    body: List[str] = []
    if model["kind"] == "docx":
        items_open = False
        for block in model["blocks"]:
            kind = block["kind"]
            if kind == "item":
                if not items_open:
                    body.append("<ul>")
                    items_open = True
                body.append(f"<li>{_runs(block['runs'])}</li>")
                continue
            if items_open:
                body.append("</ul>")
                items_open = False
            if kind == "heading":
                body.append(
                    f"<h{block['level'] + 1}>{_runs(block['runs'])}</h{block['level'] + 1}>"
                )
            elif kind == "para":
                body.append(f"<p>{_runs(block['runs'])}</p>")
            elif kind == "table":
                rows = "".join(
                    "<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>"
                    for row in block["rows"]
                )
                body.append(f"<table>{rows}</table>")
            elif kind == "picture":
                body.append(_picture(block["src"]))
            elif kind == "note":
                body.append(f'<p class="note">{html.escape(block["text"])}</p>')
        if items_open:
            body.append("</ul>")
    else:
        for number, slide in enumerate(model["slides"], start=1):
            title = slide["title"] or f"{number}"
            parts = [f"<h2>{html.escape(title)}</h2>"]
            if slide["lines"]:
                parts.append(
                    "<ul>"
                    + "".join(f"<li>{html.escape(line)}</li>" for line in slide["lines"])
                    + "</ul>"
                )
            parts.extend(_picture(src) for src in slide["pictures"])
            body.append('<section class="slide">' + "".join(parts) + "</section>")
    klass = scheme if scheme in ("light", "dark") else ""
    return (
        '<!doctype html><html lang="en" class="' + klass + '"><head><meta charset="utf-8">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src data:; style-src 'unsafe-inline'\">"
        f"<title>{html.escape(name)}</title><style>{STYLE}</style></head>"
        f'<body><main class="page">{"".join(body)}</main></body></html>'
    )


def preview(raw: bytes, name: str, suffix: str, scheme: str = "system") -> str:
    return render(build(raw, name, suffix), name, scheme)
