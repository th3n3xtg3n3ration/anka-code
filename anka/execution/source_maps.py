# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Which parts of the original JavaScript or TypeScript ran, when something else was executed.

Two sources: the source maps that Node notes along with what ran, and the reports of Jest and
Vitest, whose own coverage tools know how they compiled a file. Whatever does not fit the
current text of a file is no evidence at all.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple
from urllib.parse import unquote, urlsplit

# Start and end in characters, and whether that part ran; later ones win.
Range = Tuple[int, int, bool]
DIGITS = {
    character: number
    for number, character in enumerate(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    )
}
# Lists of names become functions when compiled, which only run if somebody reads the name.
NAMES_ONLY = re.compile(
    r"^[ \t]*(?:export|import)\b[ \t]*(?:type[ \t]+)?(?:\w+[ \t]*,[ \t]*)?(?:\{[^{}]*\}|\*)[^\n]*",
    re.MULTILINE,
)
# What stands before a part that may be skipped. The compiler makes more such parts of its own,
# for "?." for example, and those say nothing about the line they come from.
CHOICE = re.compile(r"(?:[^?]\?|:|&&|\|\||\?\?)[\s(]*\Z")
# Compilers and Python would not agree on where lines end.
UNUSUAL_LINES = re.compile("[\u2028\u2029]|\r(?!\n)")


class Text:
    """An original file, with places counted as JavaScript does."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.usual = not UNUSUAL_LINES.search(text)
        self.starts = [0]
        for line in text.split("\n"):
            self.starts.append(self.starts[-1] + units(line) + 1)
        self.length = self.starts[-1] - 1

    def place(self, line: int, column: Optional[int]) -> int:
        """Return a place from a line counted from 0; no column means the end of the line."""
        if not 0 <= line < len(self.starts) - 1:
            raise ValueError("no such line")
        end = self.starts[line + 1] - 1
        return end if column is None else min(self.starts[line] + max(0, column), end)

    def names_only(self) -> List[Range]:
        return [
            (units(self.text[: found.start()]), units(self.text[: found.end()]), True)
            for found in NAMES_ONLY.finditer(self.text)
        ]


def units(text: str) -> int:
    """JavaScript counts characters beyond the first 65,536 as two."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


# Maps that Node noted -----------------------------------------------------


def mapped_ranges(
    ranges: Sequence[Range], noted: Any, files: Dict[str, str], generated: Path
) -> Optional[Dict[str, List[Range]]]:
    """Carry what ran in compiled code over to its sources among ``files``.

    None: the map does not belong to this code or to the current text of a source.
    ``generated`` is where the code was loaded from, which may be the source itself.
    """
    try:
        return _mapped_ranges(ranges, noted, files, generated)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        return None


def _mapped_ranges(
    ranges: Sequence[Range], noted: Any, files: Dict[str, str], generated: Path
) -> Optional[Dict[str, List[Range]]]:
    data, lengths = noted["data"], noted["lineLengths"]
    total = sum(lengths) + len(lengths) - 1
    if not ranges or ranges[0][:2] != (0, total) or not isinstance(data, dict):
        return None
    texts: Dict[int, Tuple[str, Text]] = {}
    for number, source in enumerate(data["sources"]):
        path = local_path(source or "")
        if path in files:
            if not _is_current(data, number, files[path], Path(path), generated):
                return None
            text = Text(files[path])
            if not text.usual:
                return None
            texts[number] = (path, text)
    state = bytearray(total + 1)
    for start, end, ran in ranges:
        start, end = max(0, min(start, total)), max(0, min(end, total))
        state[start:end] = bytes([ran]) * max(0, end - start)
    points: Dict[int, Dict[int, bool]] = {number: {} for number in texts}
    starts = [0]
    for length in lengths:
        starts.append(starts[-1] + length + 1)
    for line, column, number, source_line, source_column in segments(data["mappings"]):
        if number not in texts:
            continue
        if line >= len(lengths) or column > lengths[line]:
            return None
        place = texts[number][1].place(source_line, source_column)
        # Compiled code can repeat a part of the source; it ran if any copy did.
        did = bool(state[starts[line] + column])
        points[number][place] = points[number].get(place, False) or did
    return {
        path: [*_until_next(points[number], text), *text.names_only()]
        for number, (path, text) in texts.items()
        if points[number]
    }


def _is_current(
    data: Dict[str, Any], number: int, text: str, source: Path, generated: Path
) -> bool:
    """Whether the code was compiled from this text, and not from what was there before."""
    contents = data.get("sourcesContent") or []
    if number < len(contents) and isinstance(contents[number], str):
        return bool(contents[number].lstrip("\ufeff") == text.lstrip("\ufeff"))
    if generated == source:
        return True  # Compiled while it was loaded.
    try:
        return generated.stat().st_mtime_ns > source.stat().st_mtime_ns
    except OSError:
        return False


def _until_next(points: Dict[int, bool], text: Text) -> Iterator[Range]:
    """Let each place stand for what follows on its line, up to the next one."""
    places = sorted(points)
    line = 0
    for index, place in enumerate(places):
        while text.starts[line + 1] <= place:
            line += 1
        end = text.starts[line + 1] - 1
        if index + 1 < len(places):
            end = min(end, places[index + 1])
        yield place, end, points[place]


def segments(mappings: str) -> Iterator[Tuple[int, int, int, int, int]]:
    """Return line and column in compiled code, then source, line, and column; all from 0."""
    source = source_line = source_column = 0
    for line, group in enumerate(mappings.split(";")):
        column = 0
        for segment in group.split(","):
            if not segment:
                continue
            values = _numbers(segment)
            column += values[0]
            if len(values) >= 4:
                source += values[1]
                source_line += values[2]
                source_column += values[3]
                yield line, column, source, source_line, source_column


def _numbers(segment: str) -> List[int]:
    values, value, shift = [], 0, 0
    for character in segment:
        digit = DIGITS[character]
        value |= (digit & 31) << shift
        shift += 5
        if not digit & 32:
            values.append(-(value >> 1) if value & 1 else value >> 1)
            value = shift = 0
    return values


def local_path(url: str) -> str:
    address = urlsplit(url)
    return unquote(address.path) if address.scheme in {"", "file"} else ""


# Reports of Jest and Vitest -----------------------------------------------


def report_ranges(data: Optional[bytes], files: Dict[str, str]) -> Dict[str, List[Range]]:
    """Read "coverage-final.json": which statements of ``files`` ran in the tool's own processes."""
    found = {}
    try:
        report = json.loads(data or b"{}")
        for path in set(report) & set(files):
            text = Text(files[path])
            # Reports also name files that no test loads. That says nothing about their lines.
            if text.usual and any(count > 0 for count in report[path]["s"].values()):
                found[path] = _statements(report[path], text)
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}
    return found


def _statements(entry: Dict[str, Any], text: Text) -> List[Range]:
    parts = [
        (*_span(place, text), entry["s"][name] > 0) for name, place in entry["statementMap"].items()
    ]
    choices = []
    for name, branch in entry.get("branchMap", {}).items():
        if branch["type"] not in {"cond-expr", "binary-expr"}:
            continue  # The others consist of statements.
        places = [_span(place, text) for place in branch["locations"]]
        # Several parts at one place were made by the compiler.
        if len({start for start, _end in places}) == len(places):
            choices += [(*span, count > 0) for span, count in zip(places, entry["b"][name])]
    started = {start for start, _end, ran in [*parts, *choices] if ran}
    data = text.text.encode("utf-16-le", "surrogatepass")
    for start, end, ran in choices:
        before = data[max(0, 2 * start - 200) : 2 * start].decode("utf-16-le", "ignore")
        if ran or (start not in started and CHOICE.search(before)):
            parts.append((start, end, ran))
    # From the outside to the inside, so that the innermost part decides.
    return [*sorted(parts, key=lambda part: (part[0], -part[1])), *text.names_only()]


def _span(place: Dict[str, Any], text: Text) -> Tuple[int, int]:
    first, last = place["start"], place["end"]
    # Without a column (or "Infinity", which JSON writes as null), it goes on to the line's end.
    start = text.place(first["line"] - 1, first["column"])
    return start, max(start, text.place(last["line"] - 1, last.get("column")))
