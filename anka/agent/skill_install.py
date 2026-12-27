# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Add one skill from a folder: copied whole, after a yes, into the user's own skills folder.

A skill with links, with a file that looks like a key, or too large is not added. The copy
is made in a new folder and moved into place at the end, so a stop leaves nothing half made.
"""

import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable

from anka.agent.outside import SECRET_NAME
from anka.agent.skills import MAX_FILE_BYTES, MAX_LISTED_FILES, _load

MAX_TOTAL_BYTES = 1_000_000
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


class InstallError(ValueError):
    """A skill that cannot be added; the template is shown to the user."""

    def __init__(self, template: str, **values: object) -> None:
        super().__init__(template)
        self.template = template
        self.values = values


@dataclass(frozen=True)
class Proposal:
    name: str
    description: str
    files: Dict[str, bytes]
    target: Path


def prepare(source: Path, skills_root: Path, existing: Iterable[str]) -> Proposal:
    """Read a skill folder and say what adding it would do; nothing is written here."""
    if source.is_symlink() or not source.is_dir():
        raise InstallError("Give a folder that holds a SKILL.md")
    if not (source / "SKILL.md").is_file() or (source / "SKILL.md").is_symlink():
        raise InstallError("Give a folder that holds a SKILL.md")
    skill = _load(source)
    if skill is None:
        raise InstallError("SKILL.md needs a name and a description")
    if not NAME.match(skill.name):
        raise InstallError("The skill's name uses only letters, digits and dashes")
    if skill.name in set(existing):
        raise InstallError("A skill with this name is there already: {name}", name=skill.name)
    files: Dict[str, bytes] = {}
    total = 0
    for current, dirs, names in os.walk(source, followlinks=False):
        for entry in [*dirs, *names]:
            if Path(current, entry).is_symlink():
                raise InstallError("A skill with links in it is not added")
        for name in sorted(names):
            path = Path(current, name)
            if SECRET_NAME.search(name):
                raise InstallError("A skill with a file that looks like a key is not added")
            if len(files) >= MAX_LISTED_FILES or path.stat().st_size > MAX_FILE_BYTES:
                raise InstallError(
                    "A skill has at most {limit} files of {size} bytes each",
                    limit=MAX_LISTED_FILES,
                    size=MAX_FILE_BYTES,
                )
            data = path.read_bytes()
            total += len(data)
            if total > MAX_TOTAL_BYTES:
                raise InstallError("A skill is at most {size} bytes in all", size=MAX_TOTAL_BYTES)
            files[path.relative_to(source).as_posix()] = data
    return Proposal(skill.name, skill.description, files, skills_root / skill.name)


def install(proposal: Proposal) -> Path:
    """Copy the skill into a new folder beside its place, then move it there in one step."""
    root = proposal.target.parent
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if proposal.target.exists():
        raise InstallError("A skill with this name is there already: {name}", name=proposal.name)
    temp = Path(tempfile.mkdtemp(prefix=f".{proposal.name}.anka-", dir=str(root)))
    try:
        for relative, data in proposal.files.items():
            dest = temp / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        os.replace(temp, proposal.target)
    except BaseException:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    return proposal.target
