# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Jupyter notebooks as cells: shown as their source and edited there, not in the JSON."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

from anka.agent.edits import edited
from anka.conversation.tools import ToolError

OUTPUT_CHARS = 600
# The line that stands above each cell; in new_text it begins a new cell.
HEAD = re.compile(r"^## Cell(?: \d+)? \((code|markdown|raw)\)[ \t]*\n?", re.MULTILINE)
HOW = "[A cell is changed with edit_file. To add one, put the line ## Cell (code) above its text.]"


class NotebookError(ToolError):
    """A notebook cannot be read or edited as asked; the message is for the model."""


def _source(cell: Dict[str, Any]) -> str:
    source = cell.get("source", "")
    return "".join(source) if isinstance(source, list) else str(source)


def _outputs(cell: Dict[str, Any]) -> List[str]:
    """One entry per output: a picture is marked, text is shown up to a short length."""
    shown: List[str] = []
    for output in cell.get("outputs", []) or []:
        if not isinstance(output, dict):
            continue
        data = output.get("data") or {}
        pieces: List[str] = []
        if "image/png" in data or "image/jpeg" in data:
            pieces.append("[picture]")
        if output.get("output_type") == "error":
            pieces.append(f"{output.get('ename', '')}: {output.get('evalue', '')}")
        elif "text" in output:
            pieces.append(_joined(output.get("text")))
        else:
            pieces.append(_joined(data.get("text/plain")))
        text = "\n".join(piece.strip() for piece in pieces if piece.strip())
        if text:
            shown.append(text[:OUTPUT_CHARS])
    return shown


def _joined(value: Any) -> str:
    return "".join(value) if isinstance(value, list) else str(value or "")


def load(raw: str) -> Dict[str, Any]:
    try:
        notebook = json.loads(raw)
    except ValueError as exc:
        raise NotebookError(f"the notebook is not valid JSON: {exc}") from exc
    if not isinstance(notebook, dict) or not isinstance(notebook.get("cells"), list):
        raise NotebookError("the file is not a notebook: it has no cells")
    return notebook


def _view(notebook: Dict[str, Any]) -> Tuple[List[str], List[Tuple[int, int]]]:
    """The lines shown for a notebook, and where the source of each cell begins and ends there."""
    lines: List[str] = []
    places: List[Tuple[int, int]] = []
    for number, cell in enumerate(notebook["cells"], start=1):
        cell = cell if isinstance(cell, dict) else {}
        lines.append(f"## Cell {number} ({cell.get('cell_type', '')})")
        begin = len(lines) + 1
        lines += _source(cell).splitlines()
        places.append((begin, len(lines)))
        lines += _shown_outputs(cell)
        lines.append("")
    return lines, places


def _shown_outputs(cell: Dict[str, Any]) -> List[str]:
    found = _outputs(cell) if cell.get("cell_type") == "code" else []
    return [line for text in found for line in ("[output]", *text.splitlines())]


def read_notebook(raw: str) -> str:
    """Cells with numbers, kinds, sources and short text outputs; the JSON is left out."""
    return "\n".join([*_view(load(raw))[0], HOW]) + "\n"


def is_notebook(raw: str) -> bool:
    try:
        load(raw)
    except NotebookError:
        return False
    return True


def edit_cells(
    raw: str, old: str, new: str, line: Optional[int] = None, every: bool = False
) -> Tuple[str, str, str]:
    """Return the notebook after the edit, and the cell as shown before and after, for the diff.

    ``line`` is a line of what read_notebook shows; it says which cell is meant when several
    hold the text. A changed code cell loses its outputs, which no longer belong to it.
    """
    notebook = load(raw)
    cells = notebook["cells"]
    if not old:
        raise NotebookError("old_text is empty; give the text of the cell to replace")
    places = _view(notebook)[1]
    at = next((n for n, (_, end) in enumerate(places) if line and line <= end), None)
    holding = [n for n, item in enumerate(cells) if isinstance(item, dict) and old in _source(item)]
    if every and holding:
        targets = holding
    elif len(holding) == 1:
        targets = holding
    elif at is not None and (at in holding or not holding):
        targets = [at]  # Not found word for word: the edit itself forgives spaces, or says why.
    elif holding:
        numbers = ", ".join(str(number + 1) for number in holding)
        raise NotebookError(f"cells {numbers} hold this text; give the line of the one you mean")
    else:
        raise NotebookError("no cell holds this text; read the notebook again")
    before: List[str] = []
    after: List[str] = []
    for number in reversed(targets):  # From the end, as new cells move those after them.
        item = cells[number]
        inside = line - places[number][0] + 1 if line and not every else None
        source = edited(_source(item), old, new, every, inside)
        made = _split(source, item, notebook)
        before[:0] = _described(number, [item])
        cells[number : number + 1] = made
        after[:0] = _described(number, made)
    return dump(notebook, raw), "\n".join(before) + "\n", "\n".join(after) + "\n"


def _split(source: str, item: Dict[str, Any], notebook: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The cell with its new source, and the cells that head lines in it begin."""
    first, *rest = HEAD.split(source)
    kinds, texts = rest[::2], rest[1::2]
    if texts:
        first = first.rstrip("\n")
        texts = [text.strip("\n") for text in texts]
    changed = dict(item, source=first.splitlines(keepends=True))
    if item.get("cell_type") == "code":
        changed.update(outputs=[], execution_count=None)
    made = [changed] if first or not texts else []
    for kind, text in zip(kinds, texts):
        cell: Dict[str, Any] = {"cell_type": kind, "metadata": {}}
        if any("id" in other for other in notebook["cells"] if isinstance(other, dict)):
            cell["id"] = uuid.uuid4().hex[:8]
        if kind == "code":
            cell.update(execution_count=None, outputs=[])
        made.append(dict(cell, source=text.splitlines(keepends=True)))
    return made


def _described(number: int, cells: List[Dict[str, Any]]) -> List[str]:
    """Cells as the diff shows them, with the outputs that an edit takes away."""
    lines: List[str] = []
    for place, cell in enumerate(cells, start=number + 1):
        lines.append(f"## Cell {place} ({cell.get('cell_type', '')})")
        lines += [*_source(cell).splitlines(), *_shown_outputs(cell)]
    return lines


def dump(notebook: Dict[str, Any], raw: str) -> str:
    """JSON in the indentation, line ends and way of writing letters that the file had."""
    escaped = raw.isascii() and "\\u" in raw
    text = json.dumps(notebook, indent=_indent(raw), ensure_ascii=escaped)
    text += "\n" if raw.endswith("\n") else ""
    return text.replace("\n", "\r\n") if "\r\n" in raw else text


def _indent(raw: str) -> Any:
    if "\n" not in raw.strip():
        return None
    found = re.search(r"^( +|\t)\S", raw, re.MULTILINE)
    if found is None:
        return 1
    return "\t" if found.group(1) == "\t" else len(found.group(1))
