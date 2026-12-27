# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Folders outside the project that the user names, searched as text, read only.

Only the user's command adds a folder: a project's files cannot name one. Nothing is written
to a folder, links are not followed, and files that look like keys or secrets are skipped.
"""

import json
import os
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import List, Optional

from anka.workspace import atomic_write, config_root

MAX_FOLDERS = 5
MAX_FILES = 2_000
MAX_FILE_BYTES = 300_000
MAX_HITS = 50
MAX_LINE_CHARS = 200
SKIPPED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
# Names that hold keys or passwords; never read, not even on a user's request.
SECRET_NAME = re.compile(
    r"(^\.env|\.pem$|\.key$|\.p12$|id_rsa|id_ed25519|secret|credential|password)", re.I
)


@dataclass(frozen=True)
class Hit:
    path: str
    line: int
    text: str


class OutsideError(ValueError):
    """A folder that cannot be added or removed; the template is shown to the user."""

    def __init__(self, template: str, **values: object) -> None:
        super().__init__(template)
        self.template = template
        self.values = values


class OutsideFolders:
    """The folders of one project, kept in the user's own folder, never in the project."""

    def __init__(self, root_path: Path, path: Optional[Path] = None) -> None:
        self.key = str(root_path.resolve())
        self.root = root_path.resolve()
        self.path = (
            path or config_root() / "folders" / f"{sha256(self.key.encode()).hexdigest()[:16]}.json"
        )

    def all(self) -> List[str]:
        if not self.path.is_file() or self.path.is_symlink():
            return []
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(stored, dict) or stored.get("project") != self.key:
            return []
        return [item for item in stored.get("folders", []) if isinstance(item, str)]

    def add(self, folder: str) -> str:
        """Keep one more folder; it must exist, be a real folder, and lie outside the project."""
        path = Path(folder).expanduser()
        if not path.is_absolute():
            raise OutsideError("Give the folder's full path")
        if path.is_symlink() or not path.is_dir():
            raise OutsideError("That is not a folder, or it is a link")
        resolved = path.resolve()
        if resolved == Path(resolved.anchor):
            raise OutsideError("The whole disk is not a folder to search")
        if resolved == self.root or self.root in resolved.parents or resolved in self.root.parents:
            raise OutsideError("That folder is the project or inside it, or holds it")
        if resolved == config_root().resolve() or config_root().resolve() in resolved.parents:
            raise OutsideError("Anka's own folder is not searched")
        known = self.all()
        if str(resolved) in known:
            raise OutsideError("That folder is added already")
        if len(known) >= MAX_FOLDERS:
            raise OutsideError(
                "There are {limit} folders already, and that is the most", limit=MAX_FOLDERS
            )
        self._save([*known, str(resolved)])
        return str(resolved)

    def remove(self, folder: str) -> None:
        known = self.all()
        if folder not in known:
            raise OutsideError("That folder is not in the list")
        self._save([item for item in known if item != folder])

    def search(self, words: str) -> List[Hit]:
        """Lines that hold every word, read only; stops at the limits."""
        needles = [word.casefold() for word in words.split() if word]
        if not needles:
            return []
        hits: List[Hit] = []
        files = 0
        for folder in self.all():
            for current, dirs, names in os.walk(folder, followlinks=False):
                dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS and not d.startswith("."))
                for name in sorted(names):
                    files += 1
                    if files > MAX_FILES:
                        return hits
                    path = Path(current, name)
                    for hit in _lines_with(path, needles):
                        hits.append(hit)
                        if len(hits) >= MAX_HITS:
                            return hits
        return hits

    def _save(self, folders: List[str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        document = {"project": self.key, "folders": folders}
        atomic_write(self.path, json.dumps(document, indent=2, ensure_ascii=False).encode("utf-8"))


def _lines_with(path: Path, needles: List[str]) -> List[Hit]:
    if SECRET_NAME.search(path.name) or path.is_symlink():
        return []
    try:
        if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            return []
        with open(path, "rb") as handle:
            raw = handle.read(MAX_FILE_BYTES)
    except OSError:
        return []
    if b"\0" in raw:  # Not text.
        return []
    found = []
    for number, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), start=1):
        if all(needle in line.casefold() for needle in needles):
            found.append(Hit(str(path), number, line.strip()[:MAX_LINE_CHARS]))
    return found
