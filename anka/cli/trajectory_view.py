# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""``anka inspect``: show a trajectory file step by step, as text or as JSON lines.

The file may come from anyone, so every text is cleaned of control characters, damaged lines
are reported and skipped, and nothing is read whole.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any, Optional

import typer

from anka.cli.language import t
from anka.cli.ui.style import printable
from anka.execution.trajectory import (
    DAMAGE_NOT_JSON,
    DAMAGE_NOT_STEP,
    DAMAGE_TOO_LONG,
    Damage,
    Step,
    read_steps,
)

BRIEF_CHARS = 100


def show_trajectory(path: Path, step: Optional[int] = None, as_json: bool = False) -> None:
    """Print every step, or the one asked for; raise ValueError when that cannot be done."""
    try:
        mode = os.stat(path).st_mode
    except OSError as exc:
        raise ValueError(t("Cannot read {path}", path=printable(str(path)))) from exc
    if not stat.S_ISREG(mode):
        raise ValueError(t("Cannot read {path}", path=printable(str(path))))
    if step is not None:
        for item in read_steps(path):
            if isinstance(item, Step) and item.number == step:
                typer.echo(_dump(_full(item)) if as_json else _text_full(item))
                return
        raise ValueError(t("No step {number} in this file", number=step))
    for item in read_steps(path):  # One line at a time, so a long file uses little memory.
        if isinstance(item, Damage):
            if as_json:
                typer.echo(_dump({"damaged": item.line, "reason": item.reason}))
            else:
                reason = _damage_reason(item.reason)
                typer.echo(
                    t(
                        "Line {line} is damaged and was skipped: {reason}",
                        line=item.line,
                        reason=reason,
                    )
                )
        elif as_json:
            typer.echo(_dump(_full(item)))
        else:
            typer.echo(_text_brief(item))


def _damage_reason(code: str) -> str:
    if code == DAMAGE_TOO_LONG:
        return t("the line is longer than 2 MiB")
    if code == DAMAGE_NOT_JSON:
        return t("it is not JSON")
    if code == DAMAGE_NOT_STEP:
        return t("it is not a step")
    return t("unknown")


def _clean(value: Any, depth: int = 0) -> Any:
    """Strip control characters from every text, so that the terminal stays as it was."""
    if isinstance(value, str):
        return printable(value)
    if isinstance(value, dict):
        return {printable(str(key)): _clean(part, depth + 1) for key, part in value.items()}
    if isinstance(value, list):
        return [_clean(part, depth + 1) for part in value] if depth < 50 else "…"
    return value


def _full(item: Step) -> dict:
    return {"step": item.number, "line": item.line, "record": _clean(item.record)}


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _brief_text(value: Any) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= BRIEF_CHARS else text[:BRIEF_CHARS] + "…"


def _text_brief(item: Step) -> str:
    record = _clean(item.record)
    kind = record["type"]
    if kind == "tool":
        failed = f" ({t('failed')})" if record.get("failed") else ""
        summary = f"{record.get('name', '')} {_brief_text(record.get('arguments'))}{failed}"
    elif kind == "request":
        summary = (
            f"{record.get('model', '')}: {record.get('prompt_tokens', 0)} → "
            f"{record.get('completion_tokens', 0)} {t('tokens')}"
        )
    elif kind == "tests":
        summary = f"{record.get('status', '')}: {record.get('reason', '')}"
    elif kind == "outcome":
        summary = f"{record.get('status', '')} {record.get('failure') or ''}".rstrip()
    elif kind == "task":
        summary = record.get("text", "")
    else:
        summary = record.get("text", "")
    return f"{item.number:>5}  {kind:<8}  {_brief_text(summary)}"


def _text_full(item: Step) -> str:
    record = _clean(item.record)
    lines = [
        t(
            "Step {number} (line {line}): {kind}",
            number=item.number,
            line=item.line,
            kind=record["type"],
        )
    ]
    for key, value in record.items():
        if key == "type":
            continue
        if isinstance(value, str) and "\n" in value:
            body = "\n".join(f"    {line}" for line in value.splitlines())
            lines.append(f"{key}:\n{body}")
        elif isinstance(value, str):
            lines.append(f"{key}: {value}")
        else:
            lines.append(f"{key}: {_dump(value)}")
    return "\n".join(lines)
