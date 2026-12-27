# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Every version of a page that Anka changed is kept, so that an earlier one can come back.

Checkpoints undo a turn and are pruned; this store is for pages over many turns. Each change of a
page (HTML, SVG and similar, see ``PAGE_SUFFIXES``) adds its new text, and the first change adds
the text it replaced, so the history starts from what was there. Versions are kept outside the
project, under the Anka folder, one file per version with a small index. A version is only added
when it differs from the last one. Putting one back is an ordinary edit: the console runs it
through the same approvals and rules as any other change.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from anka.agent.pages import PAGE_SUFFIXES
from anka.workspace import atomic_write, config_root

# A page larger than this is not kept; the limit is named in docs/limits.md.
MAX_BYTES = 2_000_000


def is_page(relative: str) -> bool:
    return Path(relative).suffix.lower() in PAGE_SUFFIXES


def _folder(root: Path, relative: str) -> Path:
    key = hashlib.sha256(f"{root.resolve()}\0{relative}".encode("utf-8")).hexdigest()[:32]
    return config_root() / "page-versions" / key


def _index(folder: Path) -> List[Dict[str, Any]]:
    try:
        data = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def record(root: Path, relative: str, before: Optional[bytes], after: Optional[bytes]) -> bool:
    """Keep the versions of one change of a page; True when something was kept."""
    if after is None or not is_page(relative) or len(after) > MAX_BYTES:
        return False
    folder = _folder(root, relative)
    versions = _index(folder)
    if not versions and before is not None and len(before) <= MAX_BYTES:
        _add(folder, versions, before)
    return _add(folder, versions, after)


def _add(folder: Path, versions: List[Dict[str, Any]], content: bytes) -> bool:
    digest = hashlib.sha256(content).hexdigest()
    if versions and versions[-1]["sha256"] == digest:
        return False  # The same text as the last version: nothing new to keep.
    number = len(versions) + 1
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    # The file is written before the index names it, so an index never names a missing file.
    atomic_write(folder / f"{number:05d}.bin", content)
    versions.append(
        {
            "number": number,
            "sha256": digest,
            "bytes": len(content),
            "time": time.strftime("%Y-%m-%d %H:%M", time.localtime()),
        }
    )
    atomic_write(folder / "index.json", json.dumps(versions).encode("utf-8"))
    return True


def history(root: Path, relative: str) -> List[Dict[str, Any]]:
    """The kept versions of a page, oldest first; empty when none are kept."""
    return _index(_folder(root, relative))


def read(root: Path, relative: str, number: int) -> Optional[bytes]:
    """The text of one version, checked against its digest; None when it is missing or changed."""
    folder = _folder(root, relative)
    for item in _index(folder):
        if item.get("number") == number:
            try:
                data = (folder / f"{number:05d}.bin").read_bytes()
            except OSError:
                return None
            return data if hashlib.sha256(data).hexdigest() == item.get("sha256") else None
    return None
