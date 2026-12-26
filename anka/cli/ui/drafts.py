# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A request put aside with Ctrl+S: kept in Anka's state folder until it is sent."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from anka.screen.privacy import redact
from anka.workspace import config_root

Draft = Tuple[str, List[Tuple[str, str]]]
MAX_DRAFTS = 20


def _path(root_path: Path) -> Path:
    key = hashlib.sha256(str(root_path.resolve()).encode("utf-8")).hexdigest()[:20]
    return config_root() / "drafts" / f"{key}.json"


def _read(root_path: Path) -> List[Draft]:
    try:
        data = json.loads(_path(root_path).read_text(encoding="utf-8"))
        return [
            (str(item["text"]), [(str(label), str(paste)) for label, paste in item["pastes"]])
            for item in data["drafts"]
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _write(root_path: Path, kept: Sequence[Draft]) -> None:
    path = _path(root_path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    items = [{"text": text, "pastes": [list(item) for item in pastes]} for text, pastes in kept]
    # Prompts may quote private code, so nobody else may read them.
    temporary = path.with_suffix(".tmp")
    handle = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as writer:
        json.dump({"drafts": items}, writer)
    os.replace(temporary, path)


def keep(
    root_path: Path, text: str, pastes: Sequence[Tuple[str, str]], again: bool = False
) -> bool:
    """Put a draft on the others; False, and nothing written, when it looks like it holds a secret.

    ``again`` puts back the one that was just brought back, in its own place.
    """
    if redact(text) != text or any(redact(paste) != paste for _label, paste in pastes):
        return False
    kept = _read(root_path)
    _write(root_path, [*(kept[:-1] if again else kept), (text, list(pastes))][-MAX_DRAFTS:])
    return True


def load(root_path: Path) -> Optional[Draft]:
    """The last draft put aside for this folder, with the labels of its pastes and pictures."""
    kept = _read(root_path)
    return kept[-1] if kept else None


def forget(root_path: Path) -> None:
    """Remove the last draft, once its request is sent."""
    kept = _read(root_path)[:-1]
    try:
        if kept:
            _write(root_path, kept)
        else:
            _path(root_path).unlink()
    except OSError:
        pass
