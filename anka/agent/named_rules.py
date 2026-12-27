# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Rule files that apply only when the user names them, loaded by name on the user's word.

Other tools keep such rules for the user to ask for. Their text is reference: it is added to
the conversation as data the user chose, and it gives no order beyond what the user asks.
"""

from pathlib import Path
from typing import List, Tuple

from anka.agent.instructions import (
    MAX_HEAD_LINES,
    MAX_LISTED,
    MAX_PATTERN_CHARS,
    _cline,
    _copilot,
    _cursor,
    _kiro,
    _windsurf,
    read_text,
    safe_to_send,
    split_head,
)

# Folder, pattern and the reading of its front matter, as the instruction discovery has them.
PLACES = (
    (".cursor/rules", "**/*.mdc", _cursor),
    (".github/instructions", "**/*.instructions.md", _copilot),
    (".kiro/steering", "*.md", _kiro),
    (".windsurf/rules", "*.md", _windsurf),
    (".clinerules", "*.md", _cline),
)


class RuleError(ValueError):
    """A rule that cannot be loaded; the template is shown to the user."""

    def __init__(self, template: str, **values: object) -> None:
        super().__init__(template)
        self.template = template
        self.values = values


def named_rules(root_path: Path) -> List[Tuple[str, Path]]:
    """The project's rule files that are for the user to name, as (name, path)."""
    found: List[Tuple[str, Path]] = []
    for folder, pattern, when in PLACES:
        place = root_path / folder
        if not place.is_dir():
            continue
        listing = place.rglob(pattern) if "**" in pattern else place.glob(pattern)
        for path in sorted(listing)[:MAX_LISTED]:
            if not path.is_file() or not safe_to_send(root_path, path):
                continue
            try:
                fields, _body = split_head(read_text(path, MAX_HEAD_LINES * MAX_PATTERN_CHARS)[0])
            except (OSError, ValueError):
                continue
            if when(fields) is None:  # None: applies only when named.
                found.append((path.relative_to(root_path).as_posix(), path))
    return found


def load(root_path: Path, wanted: str) -> Tuple[str, str, bool]:
    """Return the name, the text and whether it was shortened, for the rule the user named."""
    for name, path in named_rules(root_path):
        if name == wanted:
            text, shortened = read_text(path)
            return name, text, shortened
    raise RuleError("There is no rule with this name: {name}", name=wanted)
