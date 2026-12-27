# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Word, Excel and PowerPoint files as text. Read only; the files come from outside."""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
from pathlib import Path
from typing import Dict, List, Optional
from xml.etree import ElementTree

OFFICE_SUFFIXES = (".docx", ".xlsx", ".pptx")
MAX_OFFICE_BYTES = 50_000_000
# Part count and unpacked size limit what a small zip can expand into.
MAX_PARTS = 2000
MAX_UNPACKED_BYTES = 200_000_000
MAX_OFFICE_CHARS = 400_000

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
# A DOCTYPE can declare entities that expand without end; no Office file needs one.
DECLARATION = re.compile(rb"<!(?:DOCTYPE|ENTITY)", re.IGNORECASE)


def is_office(path: Path) -> bool:
    return path.suffix.lower() in OFFICE_SUFFIXES


def read_office(path: Path) -> str:
    """Return the text of a Word, Excel or PowerPoint file, as one string."""
    try:
        return read_office_bytes(path.read_bytes(), path.name, path.suffix.lower())
    except OSError as exc:
        raise RuntimeError(f"{path.name} could not be read: {exc}") from exc


def read_office_bytes(raw: bytes, name: str, suffix: str) -> str:
    if len(raw) > MAX_OFFICE_BYTES:
        raise RuntimeError(f"{name} is larger than 50 MB")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as package:
            _check_package(package, name)
            if suffix == ".docx":
                text = _word(package)
            elif suffix == ".xlsx":
                text = _excel(package)
            elif suffix == ".pptx":
                text = _powerpoint(package)
            else:
                raise RuntimeError(f"{name} is not a Word, Excel or PowerPoint file")
    except zipfile.BadZipFile as exc:
        raise RuntimeError(f"{name} could not be read: it is not a zip package") from exc
    except RuntimeError:
        raise
    except (KeyError, ValueError, OSError, ElementTree.ParseError) as exc:
        raise RuntimeError(f"{name} could not be read: {exc}") from exc
    if len(text) > MAX_OFFICE_CHARS:
        text = text[:MAX_OFFICE_CHARS] + f"\n[{name}: the rest is left out]"
    return text


def _check_package(package: zipfile.ZipFile, name: str) -> None:
    infos = package.infolist()
    if len(infos) > MAX_PARTS:
        raise RuntimeError(f"{name} has too many parts to read")
    if sum(info.file_size for info in infos) > MAX_UNPACKED_BYTES:
        raise RuntimeError(f"{name} would unpack to more than 200 MB")
    if any(info.flag_bits & 0x1 for info in infos):
        raise RuntimeError(f"{name} is protected with a password")


def _part(package: zipfile.ZipFile, part: str) -> Optional[ElementTree.Element]:
    """Parse one part; a missing part is None. Declarations are refused, never expanded."""
    try:
        data = package.read(part)
    except KeyError:
        return None
    if DECLARATION.search(data):
        raise RuntimeError(f"{part} declares entities, which Anka does not read")
    return ElementTree.fromstring(data)


def _relations(package: zipfile.ZipFile, part: str) -> Dict[str, str]:
    """Relation id to part name, for the relations of one part; external links are not followed."""
    folder, _, name = part.rpartition("/")
    root = _part(package, f"{folder}/_rels/{name}.rels".lstrip("/"))
    found: Dict[str, str] = {}
    if root is None:
        return found
    for item in root.iter(f"{{{NS['rel']}}}Relationship"):
        if item.get("TargetMode") == "External":
            continue
        target = item.get("Target", "")
        if target.startswith("/"):
            found[item.get("Id", "")] = target.lstrip("/")
        else:
            found[item.get("Id", "")] = posixpath.normpath(posixpath.join(folder, target))
    return found


def _word(package: zipfile.ZipFile) -> str:
    root = _part(package, "word/document.xml")
    if root is None:
        raise RuntimeError("the package has no document text")
    body = root.find("w:body", NS)
    lines: List[str] = []
    for block in list(body) if body is not None else []:
        tag = block.tag.rpartition("}")[2]
        if tag == "p":
            lines.append(_word_paragraph(block))
        elif tag == "tbl":
            for row in block.findall("w:tr", NS):
                cells = [
                    " ".join(_word_paragraph(p) for p in c.iter(f"{{{NS['w']}}}p"))
                    for c in row.findall("w:tc", NS)
                ]
                lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _word_paragraph(paragraph: ElementTree.Element) -> str:
    text = "".join(node.text or "" for node in paragraph.iter(f"{{{NS['w']}}}t"))
    props = paragraph.find("w:pPr", NS)
    style = ""
    if props is not None:
        named = props.find("w:pStyle", NS)
        if named is not None:
            style = named.get(f"{{{NS['w']}}}val", "")
    if re.fullmatch(r"Heading\d", style):
        return "#" * int(style[-1]) + " " + text
    if props is not None and props.find("w:numPr", NS) is not None:
        return "- " + text
    return text


def _excel(package: zipfile.ZipFile) -> str:
    strings = _shared_strings(package)
    book = _part(package, "xl/workbook.xml")
    if book is None:
        raise RuntimeError("the workbook has no sheets")
    links = _relations(package, "xl/workbook.xml")
    lines: List[str] = []
    for sheet in book.iter(f"{{{NS['x']}}}sheet"):
        target = links.get(sheet.get(f"{{{NS['r']}}}id", ""), "")
        root = _part(package, target) if target.startswith("xl/") else None
        lines.append(f"## Sheet: {sheet.get('name', '')}")
        if root is None:
            lines.append("(no data)")
            continue
        for row in root.iter(f"{{{NS['x']}}}row"):
            cells = [_excel_cell(cell, strings) for cell in row.findall("x:c", NS)]
            cells = [cell for cell in cells if cell]
            if cells:
                lines.append(f"row {row.get('r', '')}: " + " | ".join(cells))
        lines.append("")
    return "\n".join(lines).rstrip()


def _excel_cell(cell: ElementTree.Element, strings: List[str]) -> str:
    address = cell.get("r", "")
    kind = cell.get("t", "")
    value_node = cell.find("x:v", NS)
    value = value_node.text if value_node is not None and value_node.text else ""
    if kind == "s" and value.isdigit() and int(value) < len(strings):
        value = strings[int(value)]
    elif kind == "inlineStr":
        value = "".join(node.text or "" for node in cell.iter(f"{{{NS['x']}}}t"))
    formula = cell.find("x:f", NS)
    formula_text = (formula.text or "") if formula is not None else ""
    if not value and not formula_text:
        return ""
    shown = f"{address}: {value}"
    if formula_text:
        shown += f" (={formula_text})"
    return shown


def _shared_strings(package: zipfile.ZipFile) -> List[str]:
    root = _part(package, "xl/sharedStrings.xml")
    if root is None:
        return []
    return [
        "".join(node.text or "" for node in item.iter(f"{{{NS['x']}}}t"))
        for item in root.findall("x:si", NS)
    ]


def _powerpoint(package: zipfile.ZipFile) -> str:
    presentation = _part(package, "ppt/presentation.xml")
    if presentation is None:
        raise RuntimeError("the presentation has no slides")
    links = _relations(package, "ppt/presentation.xml")
    lines: List[str] = []
    slides = presentation.find("p:sldIdLst", NS)
    for number, slide in enumerate(list(slides) if slides is not None else [], start=1):
        target = links.get(slide.get(f"{{{NS['r']}}}id", ""), "")
        root = _part(package, target) if target.startswith("ppt/") else None
        if root is None:
            continue
        title, body = _slide_text(root)
        lines.append(f"## Slide {number}: {title}".rstrip())
        lines.extend(body)
        notes = _slide_notes(package, target)
        if notes:
            lines.append("Notes: " + notes)
        lines.append("")
    return "\n".join(lines).rstrip()


def _slide_text(root: ElementTree.Element):
    title, body = "", []
    for shape in root.iter(f"{{{NS['p']}}}sp"):
        holder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
        is_title = holder is not None and holder.get("type") in ("title", "ctrTitle")
        paragraphs = []
        for paragraph in shape.iter(f"{{{NS['a']}}}p"):
            text = "".join(node.text or "" for node in paragraph.iter(f"{{{NS['a']}}}t"))
            if text.strip():
                paragraphs.append(text)
        if is_title:
            title = " ".join(paragraphs)
        else:
            body.extend(f"- {text}" for text in paragraphs)
    return title, body


def _slide_notes(package: zipfile.ZipFile, slide: str) -> str:
    folder, _, name = slide.rpartition("/")
    links = _relations(package, slide)
    rels = _part(package, f"{folder}/_rels/{name}.rels")
    if rels is None:
        return ""
    for item in rels.iter(f"{{{NS['rel']}}}Relationship"):
        if item.get("Type", "").endswith("/notesSlide"):
            notes = _part(package, links.get(item.get("Id", ""), ""))
            if notes is None:
                return ""
            texts = []
            for shape in notes.iter(f"{{{NS['p']}}}sp"):
                holder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
                if holder is None or holder.get("type") != "body":
                    continue
                for paragraph in shape.iter(f"{{{NS['a']}}}p"):
                    texts.append(
                        "".join(node.text or "" for node in paragraph.iter(f"{{{NS['a']}}}t"))
                    )
            return " ".join(text for text in texts if text.strip())
    return ""
