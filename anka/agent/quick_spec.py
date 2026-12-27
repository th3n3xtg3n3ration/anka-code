# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A quick spec: one model reply holds the requirements, the design and the tasks at once.

The same three files as `/spec new` writes, so the existing checks and runs read them. Nothing
is written unless all three parts are there, and none of the three may exist already.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional

from anka.cli.language import t
from anka.workspace import atomic_write

PARTS = ("requirements.md", "design.md", "tasks.md")
PICTURES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})
TEXTS = frozenset({".md", ".txt"})


def split_reply(reply: str) -> Optional[Dict[str, str]]:
    """Cut the reply at its lines `## FILE: <name>`; None unless each part comes once, non-empty."""
    parts: Dict[str, List[str]] = {}
    current: Optional[str] = None
    for line in (reply or "").splitlines():
        if line.startswith("## FILE:"):
            name = line[len("## FILE:") :].strip()
            if name not in PARTS or name in parts:
                return None
            current = name
            parts[name] = []
            continue
        if current is not None:
            parts[current].append(line)
    if set(parts) != set(PARTS):
        return None
    texts = {name: "\n".join(lines).strip() + "\n" for name, lines in parts.items()}
    return texts if all(text.strip() for text in texts.values()) else None


def write_quick(folder: Path, texts: Dict[str, str], root: Path) -> List[str]:
    """Write the three files into a new spec folder inside the project; all or nothing."""
    root_real = root.resolve()
    target = folder.resolve()
    if not target.is_relative_to(root_real):
        raise ValueError(t("The spec folder must be inside the project"))
    if set(texts) != set(PARTS):
        raise ValueError(t("A quick spec has three files"))
    if any((target / name).exists() for name in PARTS):
        raise FileExistsError(t("This spec already has files: {name}", name=folder.name))
    target.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    try:
        for name in PARTS:
            atomic_write(target / name, texts[name].encode("utf-8"))
            written.append(target / name)
    except BaseException:
        for path in written:  # Never leave two of the three files of a spec.
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
        raise
    return [str(path.relative_to(root_real).as_posix()) for path in written]


def design_source(name: str, can_see_pictures: bool) -> str:
    """Which kind of design a file is: "text", or "picture" when the model can see pictures."""
    suffix = Path(name).suffix.lower()
    if suffix in TEXTS:
        return "text"
    if suffix in PICTURES:
        if can_see_pictures:
            return "picture"
        raise ValueError(
            t("This model cannot see pictures: give the design as text, or use a model that can")
        )
    raise ValueError(t("A design is a text or a picture file"))
