# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Files the model must never read: the ``private_files`` globs of the settings.

The user's own list is read from the user's settings; the project's ``.anka.yaml`` may only add
to it, and only when the user has said yes to that file. Every reader of project files asks
``is_private``, and every command that may print them is given ``pathspecs`` or the sandbox list.
"""

from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Iterable, List, Optional, Sequence


def patterns_for(root: Path) -> List[str]:
    """The globs that hide files in this project, from the settings in force."""
    from anka.cli.config.manager import ConfigError, ConfigManager

    try:
        return list(ConfigManager(workspace_path=root).load_config().private_files)
    except ConfigError:
        # The settings are reported when the agent starts; the built-in names still apply.
        return []


def _clean(pattern: str) -> str:
    text = pattern.strip().replace("\\", "/")
    while text.startswith("./") or text.startswith("**/"):
        text = text[2:] if text.startswith("./") else text[3:]
    return text.strip("/")


def is_private(relative: str, patterns: Optional[Sequence[str]]) -> bool:
    """Whether a project path, or any folder above it, matches one of the globs.

    A glob without a slash matches a name at any depth; with a slash it matches the path from
    the project's root. Case is ignored: macOS and Windows folders often are.
    """
    if not patterns:
        return False
    parts = [part for part in relative.replace("\\", "/").split("/") if part not in ("", ".")]
    if not parts:
        return False
    prefixes = ["/".join(parts[: index + 1]) for index in range(len(parts))]
    for pattern in patterns:
        glob = _clean(str(pattern))
        if not glob or ".." in glob.split("/"):
            continue
        candidates: Iterable[str] = prefixes if "/" in glob else parts
        if any(fnmatch.fnmatchcase(each.casefold(), glob.casefold()) for each in candidates):
            return True
    return False


def pathspecs(patterns: Optional[Sequence[str]]) -> List[str]:
    """Git pathspecs that leave these files out of a diff or a listing."""
    specs: List[str] = []
    for pattern in patterns or ():
        glob = _clean(str(pattern))
        if not glob or ".." in glob.split("/"):
            continue
        base = glob if "/" in glob else f"**/{glob}"
        for form in (base, f"{base}/**"):
            spec = f":(exclude,icase,glob){form}"
            if spec not in specs:
                specs.append(spec)
    return specs
