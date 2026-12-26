# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""New lines of Go and JavaScript that no test runs, from what their own tools record."""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from anka.execution.source_maps import Range, local_path, mapped_ranges, report_ranges, units

SCRIPTS = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts")
MAX_RECORDS = 500
MAX_RECORD_BYTES = 30_000_000
WORD = re.compile(r"\w+", re.ASCII)
QUOTED = re.compile(r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`|//.*""")
# Such lines carry no behavior of their own.
BARE = {"else", "try", "finally", "do", "default", "return"}
GO_BLOCK = re.compile(r"^(.+):(\d+)\.(\d+),(\d+)\.(\d+) \d+ (\d+)$")
# What Jest and Vitest (with Istanbul) write into the code they measure themselves.
MEASURED = re.compile(r"cov_\w+")
# These end their own processes before Node can write down what ran in them.
RUNNERS = re.compile(r"/node_modules/(?:vitest|jest-cli|jest-runner|@jest/core)/")
# Node puts this after code from which it removed the types.
ADDED = len("\n\n//# sourceURL=")
NOTHING, KNOWN, RAN = b"\0", b"\1", b"\2"


def read_record(path: Path, limit: int = MAX_RECORD_BYTES) -> Optional[bytes]:
    """Read what tests may have replaced: only an ordinary file of a sensible size counts."""
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    # Opening a pipe would wait forever for somebody to write.
    flags |= getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        with open(os.open(path, flags), "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                return None
            data = source.read(limit + 1)
    except OSError:
        return None
    return data if len(data) <= limit else None


def script_ranges(
    folder: Path, files: Dict[str, str], report: Optional[Path] = None
) -> Dict[str, List[List[Range]]]:
    """Read what Node wrote into NODE_V8_COVERAGE: per file, the ranges of each process.

    ``files`` maps real paths to their text, and ``report`` is what Jest or Vitest found out
    about the code they ran themselves. Positions in compiled code mean nothing without a
    source map; a file that ran in such a form anywhere is left out.
    """
    found: Dict[str, List[List[Range]]] = {}
    measured = report_ranges(read_record(report), files) if report is not None else {}
    for path, ranges in measured.items():
        found[path] = [ranges]
    foreign = set()
    only_measured = bool(measured)
    records = [] if folder.is_symlink() else sorted(folder.glob("*.json"))
    if len(records) > MAX_RECORDS:
        return {}  # What the rest would say is unknown.
    for record in records:
        data = read_record(record)
        if data is None:
            return {}
        try:
            content = json.loads(data)
            maps = content.get("source-map-cache") or {}
            for script in content["result"]:
                url = script["url"]
                only_measured = only_measured or RUNNERS.search(url) is not None
                path = local_path(url)
                if path not in files and url not in maps:
                    continue
                if path in measured and any(
                    MEASURED.fullmatch(function["functionName"]) for function in script["functions"]
                ):
                    continue  # Part of the report already.
                ranges = [
                    (int(part["startOffset"]), int(part["endOffset"]), part["count"] > 0)
                    for function in script["functions"]
                    for part in function["ranges"]
                ]
                if path in files and _is_as_written(ranges, files[path], url):
                    found.setdefault(path, []).append(ranges)
                    continue
                sources = {path} & set(files)
                carried = None
                if url in maps:
                    names = (maps[url].get("data") or {}).get("sources") or []
                    sources |= {local_path(name or "") for name in names} & set(files)
                    if sources:
                        carried = mapped_ranges(ranges, maps[url], files, Path(path))
                foreign |= sources - set(carried or {})
                for source, parts in (carried or {}).items():
                    found.setdefault(source, []).append(parts)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            continue  # Cut off, because the process was killed.
    if only_measured:
        foreign |= set(found) - set(measured)
    return {path: ranges for path, ranges in found.items() if path not in foreign}


def _is_as_written(ranges: Sequence[Range], text: str, url: str) -> bool:
    """Whether the positions are those in the file; removed types leave spaces behind."""
    length = units(text)
    return bool(ranges) and ranges[0][:2] in {(0, length), (0, length + ADDED + units(url))}


def go_ranges(profile: Path, module: str, files: Dict[str, str]) -> Dict[str, List[List[Range]]]:
    """Read a Go coverage profile; ``files`` maps paths in the module to their text."""
    lines = (read_record(profile) or b"").decode("utf-8", errors="replace").splitlines()
    starts = {path: _line_starts(text) for path, text in files.items()}
    found: Dict[str, Dict[Tuple[int, int], bool]] = {}
    for line in lines:
        block = GO_BLOCK.match(line)
        path = block[1][len(module) + 1 :] if block and block[1].startswith(f"{module}/") else ""
        if block is None or path not in files:
            continue
        first, column, last, end, count = (int(value) for value in block.groups()[1:])
        if not 0 < first <= last < len(starts[path]):
            return {}
        place = (starts[path][first - 1] + column - 1, starts[path][last - 1] + end - 1)
        # Each tested package reports every block once more.
        blocks = found.setdefault(path, {})
        blocks[place] = blocks.get(place, False) or count > 0
    return {path: [[(a, b, ran) for (a, b), ran in found[path].items()]] for path in found}


def _line_starts(text: str) -> List[int]:
    starts = [0]
    for line in text.encode("utf-8").split(b"\n"):
        starts.append(starts[-1] + len(line) + 1)
    return starts


def _comment_goes_on(line: str, in_comment: bool) -> bool:
    if in_comment:
        _comment, end, line = line.partition("*/")
        if not end:
            return True
    # A pattern such as 'src/**/*.js' is no comment.
    line = QUOTED.sub("", line)
    return "/*" in line and "*/" not in line.rpartition("/*")[2]


def lines_not_run(
    text: str, new: Iterable[int], processes: Sequence[Sequence[Range]], encoding: str
) -> List[int]:
    """Return the new lines of which some part is known not to have run, and no part ran.

    ``encoding`` is what the positions count: "utf-16-le" for JavaScript, "utf-8" for Go.
    """
    size = 2 if encoding == "utf-16-le" else 1
    data = text.encode(encoding)
    length = len(data) // size
    # One byte for each position; as whole numbers, all processes are combined at once.
    all_ran = all_known = 0
    for ranges in processes:
        state = bytearray(length)
        for start, end, did in ranges:
            start, end = max(0, min(start, length)), max(0, min(end, length))
            state[start:end] = (RAN if did else KNOWN) * max(0, end - start)
        all_known |= int.from_bytes(state, "big")
        all_ran |= int.from_bytes(state.replace(KNOWN, NOTHING), "big")
    known, ran = all_known.to_bytes(length, "big"), all_ran.to_bytes(length, "big")
    wanted, found, start = set(new), [], 0
    in_comment = False
    for number, line in enumerate(text.split("\n"), start=1):
        units = len(line.encode(encoding)) // size
        bare = line.strip()
        comment = in_comment or bare.startswith(("//", "/*"))
        in_comment = _comment_goes_on(bare, in_comment)
        if number in wanted and not comment and set(WORD.findall(bare)) - BARE:
            offset = 0
            parts = []
            # A note behind the code belongs to whatever comes next, which may have run.
            notes = [text.start() for text in QUOTED.finditer(line) if text[0].startswith("//")]
            for character in line[: notes[0]] if notes else line:
                width = len(character.encode(encoding)) // size
                if character.isalnum() or character == "_":
                    parts.append(start + offset)
                offset += width
            if any(known[item] for item in parts) and not any(ran[item] for item in parts):
                found.append(number)
        start += units + 1
    return found
