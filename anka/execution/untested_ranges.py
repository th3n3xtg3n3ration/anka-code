"""New lines of Go and JavaScript that no test runs, from what their own tools record."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple
from urllib.parse import unquote, urlsplit

SCRIPTS = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts")
MAX_RECORDS = 500
MAX_RECORD_BYTES = 30_000_000
WORD = re.compile(r"\w+", re.ASCII)
# Such lines carry no behavior of their own.
BARE = {"else", "try", "finally", "do", "default", "return"}
GO_BLOCK = re.compile(r"^(.+):(\d+)\.(\d+),(\d+)\.(\d+) \d+ (\d+)$")
# Start and end in characters, and whether that part ran; later ones win.
Range = Tuple[int, int, bool]
NOTHING, KNOWN, RAN = b"\0", b"\1", b"\2"


def script_ranges(folder: Path, files: Dict[str, str]) -> Dict[str, List[List[Range]]]:
    """Read what Node wrote into NODE_V8_COVERAGE: per file, the ranges of each process.

    ``files`` maps real paths to their text. Compiled code has another length than its
    source, so its positions mean nothing here; such files are left out.
    """
    found: Dict[str, List[List[Range]]] = {}
    foreign = set()
    for record in sorted(folder.glob("*.json"))[:MAX_RECORDS]:
        if record.is_symlink() or record.stat().st_size > MAX_RECORD_BYTES:
            continue
        try:
            scripts = json.loads(record.read_text(encoding="utf-8"))["result"]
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
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return {path: ranges for path, ranges in found.items() if path not in foreign}


def _units(text: str) -> int:
    """JavaScript counts characters beyond the first 65,536 as two."""
    return len(text.encode("utf-16-le")) // 2


def go_ranges(profile: Path, module: str, files: Dict[str, str]) -> Dict[str, List[List[Range]]]:
    """Read a Go coverage profile; ``files`` maps paths in the module to their text."""
    try:
        if profile.stat().st_size > MAX_RECORD_BYTES:
            return {}
        lines = profile.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return {}
    starts = {path: _line_starts(text) for path, text in files.items()}
    found: Dict[str, Dict[Tuple[int, int], bool]] = {}
    for line in lines:
        block = GO_BLOCK.match(line)
        path = block[1][len(module) + 1 :] if block and block[1].startswith(f"{module}/") else ""
        if block is None or path not in files:
            continue
        first, column, last, end, count = (int(value) for value in block.groups()[1:])
        if last >= len(starts[path]):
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
            end = min(end, length)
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
        if "/*" in bare or in_comment:
            in_comment = "*/" not in bare.rpartition("/*")[2]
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
