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


def _path(root_path: Path) -> Path:
    key = hashlib.sha256(str(root_path.resolve()).encode("utf-8")).hexdigest()[:20]
    return config_root() / "drafts" / f"{key}.json"


def keep(root_path: Path, text: str, pastes: Sequence[Tuple[str, str]]) -> bool:
    """Write the draft; False, and nothing written, when it looks like it holds a secret."""
    if redact(text) != text or any(redact(paste) != paste for _label, paste in pastes):
        return False
    path = _path(root_path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = json.dumps({"text": text, "pastes": [list(item) for item in pastes]})
    # Prompts may quote private code, so nobody else may read them.
    temporary = path.with_suffix(".tmp")
    handle = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as writer:
        writer.write(data)
    os.replace(temporary, path)
    return True


def load(root_path: Path) -> Optional[Tuple[str, List[Tuple[str, str]]]]:
    """The draft put aside for this folder, with the labels of its long pastes and pictures."""
    try:
        data = json.loads(_path(root_path).read_text(encoding="utf-8"))
        text, pastes = data["text"], data["pastes"]
        if not isinstance(text, str):
            return None
        return text, [(str(label), str(paste)) for label, paste in pastes]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def forget(root_path: Path) -> None:
    """Remove the draft once its request is sent."""
    try:
        _path(root_path).unlink()
    except OSError:
        pass
