# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Word, Excel and PowerPoint files as text. Read only; the files come from outside."""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Iterator, List, NamedTuple, Optional, Set, Tuple
from xml.etree import ElementTree

OFFICE_SUFFIXES = (".docx", ".xlsx", ".pptx")
MAX_OFFICE_BYTES = 50_000_000
# Part count and unpacked size limit what a small zip can expand into.
MAX_PARTS = 2000
MAX_UNPACKED_BYTES = 200_000_000
MAX_PART_BYTES = 40_000_000  # One part as a tree takes many times its size in memory.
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
# In any other encoding the search above could miss one.
ENCODING = re.compile(rb"^[^>]{0,200}?encoding\s*=\s*[\"']([^\"']*)")
UTF8 = {b"utf-8", b"utf8", b"us-ascii", b"ascii"}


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
    except (KeyError, ValueError, OSError, EOFError, zlib.error, ElementTree.ParseError) as exc:
        raise RuntimeError(f"{name} could not be read: {exc}") from exc
    if not text.strip():
        return f"[{name} holds no text that Anka can read]"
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
        with package.open(part) as opened:
            data = opened.read(MAX_PART_BYTES + 1)
    except KeyError:
        return None
    if len(data) > MAX_PART_BYTES:
        raise RuntimeError(f"{part} is too large to read")
    encoding = ENCODING.match(data)
    if b"\0" in data or (encoding and encoding.group(1).lower() not in UTF8):
        raise RuntimeError(f"{part} is not UTF-8, which Anka does not read")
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


def _tag(node: ElementTree.Element) -> str:
    return node.tag.rpartition("}")[2]


def _word(package: zipfile.ZipFile) -> str:
    root = _part(package, "word/document.xml")
    if root is None:
        raise RuntimeError("the package has no document text")
    body = root.find("w:body", NS)
    levels = _word_headings(package)
    lines: List[str] = []
    for block in _word_blocks(body) if body is not None else ():
        if _tag(block) == "p":
            lines.append(_word_paragraph(block, levels))
            continue
        for row in block.findall("w:tr", NS):
            cells = [
                " ".join(_text_of(p) for p in cell.iter(f"{{{NS['w']}}}p")).replace("\n", " ")
                for cell in _word_blocks(row, "tc")
            ]
            lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _word_blocks(parent: ElementTree.Element, *wanted: str) -> Iterator[ElementTree.Element]:
    """Paragraphs and tables in order (or the wanted kinds), also those in fields to fill in."""
    for block in parent:
        if _tag(block) in (wanted or ("p", "tbl")):
            yield block
        elif _tag(block) in ("sdt", "sdtContent", "customXml", "ins"):
            yield from _word_blocks(block, *wanted)


def _word_headings(package: zipfile.ZipFile) -> Dict[str, int]:
    """Style id to heading level. The ids are in Word's language ("Balk1"); the names are not."""
    levels: Dict[str, int] = {}
    root = _part(package, "word/styles.xml")
    for style in root.iter(f"{{{NS['w']}}}style") if root is not None else ():
        named = style.find("w:name", NS)
        name = named.get(f"{{{NS['w']}}}val", "").lower() if named is not None else ""
        found = re.fullmatch(r"heading ([1-9])", name)
        if found or name == "title":
            levels[style.get(f"{{{NS['w']}}}styleId", "")] = int(found.group(1)) if found else 1
    return levels


def _text_of(node: ElementTree.Element) -> str:
    """The text below a node; the second copy that Word keeps for old versions is left out."""
    parts: List[str] = []
    for child in node:
        tag = _tag(child)
        if tag == "t":
            parts.append(child.text or "")
        elif tag == "tab":
            parts.append("\t")
        elif tag in ("br", "cr"):
            parts.append("\n")
        elif tag not in ("Fallback", "pPr", "rPr"):
            parts.append(_text_of(child))
    return "".join(parts)


def _word_paragraph(paragraph: ElementTree.Element, levels: Dict[str, int]) -> str:
    text = _text_of(paragraph)
    props = paragraph.find("w:pPr", NS)
    if props is None or not text.strip():
        return text
    named = props.find("w:pStyle", NS)
    style = named.get(f"{{{NS['w']}}}val", "") if named is not None else ""
    level = levels.get(style, 0)
    if not level and re.fullmatch(r"Heading[1-9]", style):
        level = int(style[-1])
    if level:
        return "#" * level + " " + text
    return "- " + text if props.find("w:numPr", NS) is not None else text


class _Book(NamedTuple):
    """What the cells of a workbook need to be read."""

    strings: List[str]
    dates: Set[int]  # Numbers of the cell formats that show a date or a time.
    start: datetime  # Day 0 of the dates.


def _excel(package: zipfile.ZipFile) -> str:
    book = _part(package, "xl/workbook.xml")
    if book is None:
        raise RuntimeError("the workbook has no sheets")
    props = book.find("x:workbookPr", NS)
    late = props is not None and props.get("date1904") in ("1", "true")
    start = datetime(1904, 1, 1) if late else datetime(1899, 12, 30)
    known = _Book(_shared_strings(package), _date_formats(package), start)
    links = _relations(package, "xl/workbook.xml")
    lines: List[str] = []
    for sheet in book.iter(f"{{{NS['x']}}}sheet"):
        target = links.get(sheet.get(f"{{{NS['r']}}}id", ""), "")
        root = _part(package, target) if target.startswith("xl/") else None
        hidden = " (hidden)" if sheet.get("state") in ("hidden", "veryHidden") else ""
        lines.append(f"## Sheet: {sheet.get('name', '')}{hidden}")
        before = len(lines)
        for row in root.iter(f"{{{NS['x']}}}row") if root is not None else ():
            cells = [_excel_cell(cell, known) for cell in row.findall("x:c", NS)]
            cells = [cell for cell in cells if cell]
            if cells:
                lines.append(f"row {row.get('r', '')}: " + " | ".join(cells))
        if len(lines) == before:
            lines.append("(no data)")
        lines.append("")
    return "\n".join(lines).rstrip()


def _excel_cell(cell: ElementTree.Element, book: _Book) -> str:
    kind = cell.get("t", "")
    value = cell.findtext("x:v", "", NS)
    if kind == "s" and value.isdigit() and int(value) < len(book.strings):
        value = book.strings[int(value)]
    elif kind == "inlineStr":
        value = "".join(node.text or "" for node in cell.iter(f"{{{NS['x']}}}t"))
    elif kind == "b":
        value = "TRUE" if value == "1" else "FALSE"
    elif kind in ("", "n") and cell.get("s", "").isdigit() and int(cell.get("s", "")) in book.dates:
        value = _date(value, book.start)
    formula = cell.findtext("x:f", "", NS)
    if not value and not formula:
        return ""
    shown = f"{cell.get('r', '')}: {value}" + (f" (={formula})" if formula else "")
    return " ".join(shown.splitlines())


def _date(value: str, start: datetime) -> str:
    """A day number as a date, or as a time when it is less than one day."""
    try:
        days = float(value)
        moment = start + timedelta(seconds=round(days * 86400))
    except (ValueError, OverflowError):
        return value
    if 0 <= days < 1:
        return f"{moment:%H:%M:%S}"
    return f"{moment:%Y-%m-%d}" if days == int(days) else f"{moment:%Y-%m-%d %H:%M:%S}"


def _date_formats(package: zipfile.ZipFile) -> Set[int]:
    root = _part(package, "xl/styles.xml")
    if root is None:
        return set()
    dates = {str(number) for number in (*range(14, 23), *range(45, 48))}  # Built into Excel.
    for item in root.iter(f"{{{NS['x']}}}numFmt"):
        # Texts, colors and escaped letters are no part of the pattern.
        code = re.sub(
            r'"[^"]*"|\\.|\[(?!h+\]|m+\]|s+\])[^\]]*\]|_.|\*.', "", item.get("formatCode", "")
        )
        if re.search(r"[ymdhs]", code.split(";")[0], re.IGNORECASE) and "General" not in code:
            dates.add(item.get("numFmtId", ""))
        else:
            dates.discard(item.get("numFmtId", ""))
    formats = root.findall("x:cellXfs/x:xf", NS)
    return {number for number, item in enumerate(formats) if item.get("numFmtId") in dates}


def _shared_strings(package: zipfile.ZipFile) -> List[str]:
    root = _part(package, "xl/sharedStrings.xml")
    if root is None:
        return []
    # Only the text itself; how it is read aloud (rPh, in Japanese files) stands beside it.
    return [
        "".join(
            node.text or "" for node in (*item.findall("x:t", NS), *item.findall("x:r/x:t", NS))
        )
        for item in root.findall("x:si", NS)
    ]


def _powerpoint(package: zipfile.ZipFile) -> str:
    presentation = _part(package, "ppt/presentation.xml")
    if presentation is None:
        raise RuntimeError("the presentation has no slides")
    links = _relations(package, "ppt/presentation.xml")
    lines: List[str] = []
    slides = presentation.find("p:sldIdLst", NS)
    for number, slide in enumerate(slides if slides is not None else (), start=1):
        target = links.get(slide.get(f"{{{NS['r']}}}id", ""), "")
        root = _part(package, target) if target.startswith("ppt/") else None
        if root is None:
            continue
        title, body = _slide_text(root)
        lines.append(f"## Slide {number}: {title}".rstrip(": "))
        lines.extend(body)
        notes = _slide_notes(package, target)
        if notes:
            lines.append("Notes: " + notes)
        lines.append("")
    return "\n".join(lines).rstrip()


def _slide_text(root: ElementTree.Element) -> Tuple[str, List[str]]:
    """The title of a slide, and its texts and tables in order."""
    title: str = ""
    body: List[str] = []
    for shape in root.iter():
        if _tag(shape) == "tbl":
            for row in shape.findall("a:tr", NS):
                cells = [" ".join(_drawn(cell)) for cell in row.findall("a:tc", NS)]
                body.append("| " + " | ".join(cells) + " |")
        elif _tag(shape) == "sp":
            holder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
            if holder is not None and holder.get("type") in ("title", "ctrTitle"):
                title = " ".join(_drawn(shape))
            else:
                body.extend(f"- {text}" for text in _drawn(shape))
    return title, body


def _drawn(shape: ElementTree.Element) -> List[str]:
    """The paragraphs of a shape or a table cell that hold text, each on one line."""
    texts = [_text_of(paragraph) for paragraph in shape.iter(f"{{{NS['a']}}}p")]
    return [" ".join(text.split()) for text in texts if text.strip()]


def _slide_notes(package: zipfile.ZipFile, slide: str) -> str:
    for target in _relations(package, slide).values():
        notes = _part(package, target) if target.startswith("ppt/notesSlides/") else None
        for shape in notes.iter(f"{{{NS['p']}}}sp") if notes is not None else ():
            holder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
            if holder is not None and holder.get("type") == "body":
                return " ".join(_drawn(shape))
    return ""


def check_office_bytes(raw: bytes, name: str) -> str:
    """ "" when the bytes are an Office package the reader takes; otherwise why not. The parts are read
    through the same limits as the reader: the count, the unpacked total and the size of one part,
    counted on the bytes that come out, not on the sizes the archive declares."""
    if len(raw) > MAX_OFFICE_BYTES:
        return f"{name} is larger than 50 MB"
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as package:
            _check_package(package, name)
            total = 0
            for info in package.infolist():
                read = 0
                with package.open(info) as part:
                    while True:
                        chunk = part.read(1 << 20)
                        if not chunk:
                            break
                        read += len(chunk)
                        total += len(chunk)
                        if read > MAX_PART_BYTES:
                            return f"{name} has a part too large to read"
                        if total > MAX_UNPACKED_BYTES:
                            return f"{name} would unpack to more than 200 MB"
    except RuntimeError as exc:
        return str(exc)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError, EOFError, zlib.error) as exc:
        return f"{name} could not be read: {exc}"
    return ""


MAX_PREVIEW_ROWS = 30
MAX_PREVIEW_COLUMNS = 20
CELL_REF = re.compile(r"^([A-Z]{1,3})\d+: ")


def _column(letters: str) -> int:
    number = 0
    for letter in letters:
        number = number * 26 + (ord(letter) - 64)
    return number - 1


def table_rows(raw: bytes, name: str, suffix: str) -> Tuple[List[List[str]], str]:
    """The first rows of the first sheet of an Excel file, as a grid of text, and a note.

    Cells sit under their column letters; a cell with a bar in its text is shown as it is, so the
    grid can be off by one column there. Only a sheet's first rows are read; the rest is left out.
    """
    text = read_office_bytes(raw, name, suffix)
    if suffix != ".xlsx":
        raise RuntimeError(f"{name}: only Excel sheets are shown as a table here")
    rows: List[List[str]] = []
    for line in text.splitlines():
        if line.startswith("## Sheet:"):
            if rows:
                break
            continue
        head = re.match(r"^row \d+: (.*)$", line)
        if head is None:
            continue
        grid: List[str] = []
        for cell in head.group(1).split(" | "):
            match = CELL_REF.match(cell)
            if not match:
                continue
            column = _column(match.group(1))
            if column >= MAX_PREVIEW_COLUMNS:
                continue
            grid += [""] * (column + 1 - len(grid))
            grid[column] = cell[match.end() :]
        rows.append(grid)
        if len(rows) >= MAX_PREVIEW_ROWS:
            break
    width = max((len(row) for row in rows), default=0)
    rows = [row + [""] * (width - len(row)) for row in rows]
    note = "" if len(rows) < MAX_PREVIEW_ROWS else f"{name}: the first {MAX_PREVIEW_ROWS} rows"
    return rows, note
