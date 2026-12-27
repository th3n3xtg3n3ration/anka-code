# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Jupyter notebooks as cells: shown as their source, edited one cell at a time."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from anka.agent.edits import edited
from anka.conversation.tools import ToolError

OUTPUT_CHARS = 600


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


def read_notebook(raw: str, outputs: bool = True) -> str:
    """Cells with numbers, kinds, sources and short text outputs; the JSON is left out."""
    notebook = load(raw)
    lines: List[str] = []
    for number, cell in enumerate(notebook["cells"], start=1):
        if not isinstance(cell, dict):
            continue
        kind = cell.get("cell_type", "")
        lines.append(f"## Cell {number} ({kind})")
        lines.append(_source(cell))
        if outputs and kind == "code":
            for shown in _outputs(cell):
                lines.append(f"[output]\n{shown}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def edit_cell(
    raw: str,
    old: str,
    new: str,
    cell: Optional[int] = None,
    every: bool = False,
) -> Tuple[str, str, str]:
    """Return the notebook after the edit, and its source before and after, for the diff.

    The text is found in the source of one cell (by number) or in the cells that hold it.
    The edited cell loses its outputs; the other metadata, ids and indentation stay as they are.
    """
    notebook = load(raw)
    cells = notebook["cells"]
    if not old:
        raise NotebookError("old_text is empty; give the text of the cell to replace")
    if cell is not None:
        if not 1 <= cell <= len(cells) or not isinstance(cells[cell - 1], dict):
            raise NotebookError(f"cell {cell} does not exist; the notebook has {len(cells)} cells")
        targets = [cell - 1]
    else:
        targets = [
            number
            for number, item in enumerate(cells)
            if isinstance(item, dict) and old in _source(item)
        ]
        if not targets:
            raise NotebookError("no cell holds this text")
        if len(targets) > 1 and not every:
            numbers = ", ".join(str(number + 1) for number in targets)
            raise NotebookError(f"several cells hold this text: {numbers}; give the cell number")
    before_text, after_text = [], []
    for number in targets:
        item = cells[number]
        source = _source(item)
        if old not in source:
            raise NotebookError(f"cell {number + 1} does not hold this text")
        after = edited(source, old, new, every, None)
        before_text.append(f"## Cell {number + 1} ({item.get('cell_type', '')})\n{source}")
        after_text.append(f"## Cell {number + 1} ({item.get('cell_type', '')})\n{after}")
        item["source"] = after.splitlines(keepends=True)
        if item.get("cell_type") == "code":
            item["outputs"] = []
            item["execution_count"] = None
    return dump(notebook, raw), "\n".join(before_text), "\n".join(after_text)


def dump(notebook: Dict[str, Any], raw: str) -> str:
    """JSON in the indentation and line ends the file had, with its last line end."""
    indent = _indent(raw)
    text = json.dumps(notebook, indent=indent, ensure_ascii=False) + "\n"
    if "\r\n" in raw:
        text = text.replace("\n", "\r\n")
    return text


def _indent(raw: str) -> Any:
    found = re.search(r"^( +|\t)\S", raw, re.MULTILINE)
    if found is None:
        return 1
    return "\t" if found.group(1) == "\t" else len(found.group(1))
