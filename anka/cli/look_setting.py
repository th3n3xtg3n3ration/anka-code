# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The user's own ``appearance`` setting: system, dark or light.

Reading takes the raw file, so an older Anka that does not know the key still starts. Writing
goes through the settings' own checks once the key is one of them; until then the look lasts
for this console only.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from anka.cli import settings as file_settings
from anka.cli.language import t
from anka.cli.ui.palette import APPEARANCES

KEY = "appearance"
DEFAULT = "system"


def read(path: Path) -> str:
    """The saved look; "system" when there is none, or the file cannot be read."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return DEFAULT
    value = raw.get(KEY) if isinstance(raw, dict) else None
    return value if value in APPEARANCES else DEFAULT


def save(path: Path, value: str) -> bool:
    """Write the look as the user's setting; False when this version does not know the key yet."""
    if KEY not in file_settings.leaves():
        return False
    _change, _before, after = file_settings.plan(path, KEY, value)
    file_settings.write_text(path, after)
    return True


def unsaved_note() -> str:
    return t("This version cannot save the look yet: it lasts for this console only.")
