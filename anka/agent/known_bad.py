# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Add-ons that are known to be bad: by name, by where they come from, or by a file's hash.

The list is the one shipped here plus the one the user keeps in the data folder, one entry a line:
"name: x", "source: https://host/path", or "file: <sha256 of a file>". Lines that are none of these
are skipped. The project cannot add to it, and an add-on cannot take an entry away. Nothing is sent
anywhere: the check reads only what is already on this computer. An add-on on the list is not
installed, and an update that brings one in is refused.
"""

from __future__ import annotations

import hashlib
from typing import Dict, List, Mapping, Tuple

from anka.workspace import config_root

FILE_NAME = "known-bad-add-ons.txt"
# Entries shipped with Anka. Empty until a list has been checked by hand.
SHIPPED: Tuple[str, ...] = ()
MAX_LINES = 10_000
KINDS = ("name", "source", "file")


def _normal_source(source: str) -> str:
    text = source.strip().lower().rstrip("/")
    return text[:-4] if text.endswith(".git") else text


def _parse(lines: List[str]) -> List[Tuple[str, str]]:
    found: List[Tuple[str, str]] = []
    for line in lines[:MAX_LINES]:
        kind, separator, value = line.partition(":")
        kind, value = kind.strip().lower(), value.strip()
        if not separator or kind not in KINDS or not value:
            continue  # A line that is not an entry says nothing; it is not a rule.
        found.append((kind, _normal_source(value) if kind == "source" else value.lower()))
    return found


def entries() -> List[Tuple[str, str]]:
    """Every entry in force: the shipped ones and the user's own file."""
    shipped = _parse(list(SHIPPED))
    try:
        own = (config_root() / FILE_NAME).read_text(encoding="utf-8", errors="replace")
    except OSError:
        own = ""
    return shipped + _parse(own.splitlines())


LOOK_ALIKE_ECOSYSTEMS = ("PyPI", "npm", "crates.io")


def look_alike(name: str) -> str:
    """A well-known package name this add-on name looks like (a typing mistake), or empty.

    Offline: it reads the short lists in ``package_names`` only. It is a warning, not a refusal.
    """
    from anka.agent import package_names, packages

    if any(name.lower() in words for words in package_names.LISTS.values()):
        return ""  # A well-known name itself is not a typing mistake of another.
    for ecosystem in LOOK_ALIKE_ECOSYSTEMS:
        near = packages.similar_to(name, ecosystem)
        if near:
            return near
    return ""


def found(name: str, source: str, files: Mapping[str, bytes]) -> List[str]:
    """Why an add-on is known to be bad; an empty list when nothing matches."""
    wanted = entries()
    reasons: List[str] = []
    for kind, value in wanted:
        if kind == "name" and name.lower() == value:
            reasons.append(f"name {name}")
        if kind == "source" and _normal_source(source) == value:
            reasons.append(f"source {source}")
    digests: Dict[str, str] = {}
    for path, data in files.items():
        digests[path] = hashlib.sha256(data).hexdigest()
    for kind, value in wanted:
        if kind == "file":
            for path, digest in digests.items():
                if digest == value:
                    reasons.append(f"file {path}")
    return reasons
