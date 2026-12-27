# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The user's own ``appearance`` setting: system, dark or light.

Reading takes the raw file, so a broken setting elsewhere does not change the look; writing goes
through the settings' own checks.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from anka.cli import settings as file_settings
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


def save(path: Path, value: str) -> None:
    """Write the look as the user's setting, beside the others."""
    _change, _before, after = file_settings.plan(path, KEY, value)
    file_settings.write_text(path, after)
