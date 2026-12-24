"""New lines of Go and JavaScript that no test runs, from what their own tools record."""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import unquote, urlsplit

SCRIPTS = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts")
MAX_RECORDS = 500
MAX_RECORD_BYTES = 30_000_000
WORD = re.compile(r"\w+", re.ASCII)
QUOTED = re.compile(r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`|//.*""")
# Such lines carry no behavior of their own.
BARE = {"else", "try", "finally", "do", "default", "return"}
GO_BLOCK = re.compile(r"^(.+):(\d+)\.(\d+),(\d+)\.(\d+) \d+ (\d+)$")
# Start and end in characters, and whether that part ran; later ones win.
Range = Tuple[int, int, bool]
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


def script_ranges(folder: Path, files: Dict[str, str]) -> Dict[str, List[List[Range]]]:
    """Read what Node wrote into NODE_V8_COVERAGE: per file, the ranges of each process.

    ``files`` maps real paths to their text. Compiled code has another length than its
    source, so its positions mean nothing here; such files are left out.
    """
    found: Dict[str, List[List[Range]]] = {}
    foreign = set()
    records = [] if folder.is_symlink() else sorted(folder.glob("*.json"))
    if len(records) > MAX_RECORDS:
        return {}  # What the rest would say is unknown.
    for record in records:
        data = read_record(record)
        if data is None:
            return {}
        try:
            scripts = json.loads(data)["result"]
            for script in scripts:
                address = urlsplit(script["url"])
                path = unquote(address.path)
                if address.scheme not in {"", "file"} or path not in files:
                    continue
                ranges = [
                    (int(part["startOffset"]), int(part["endOffset"]), part["count"] > 0)
                    for function in script["functions"]
                    for part in function["ranges"]
                ]
                if not ranges or ranges[0][:2] != (0, _units(files[path])):
                    foreign.add(path)
                    continue
                found.setdefault(path, []).append(ranges)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # Cut off, because the process was killed.
    return {path: ranges for path, ranges in found.items() if path not in foreign}


def _units(text: str) -> int:
    """JavaScript counts characters beyond the first 65,536 as two."""
    return len(text.encode("utf-16-le")) // 2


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
            for character in line:
                width = len(character.encode(encoding)) // size
                if character.isalnum() or character == "_":
                    parts.append(start + offset)
                offset += width
            if any(known[item] for item in parts) and not any(ran[item] for item in parts):
                found.append(number)
        start += units + 1
    return found
