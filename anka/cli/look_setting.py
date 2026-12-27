# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The user's own ``appearance`` setting: system, dark or light.

Reading takes the raw file, so a broken setting elsewhere does not change the look; writing goes
through the settings' own checks.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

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
    try:
        _change, _before, after = file_settings.plan(path, KEY, value)
    except file_settings.SettingsError:
        after = _one_line(path, value)
        if after is None:
            raise
    file_settings.write_text(path, after)


def _one_line(path: Path, value: str) -> Optional[str]:
    """The file with only this line changed, so that its comments stay; None when that is not sure."""
    if value not in APPEARANCES:
        return None
    try:
        before = path.read_text(encoding="utf-8")
        kept = [line for line in before.splitlines() if not line.startswith(f"{KEY}:")]
        after = "\n".join([*kept, f"{KEY}: {value}"]) + "\n"
        old, new = yaml.safe_load(before), yaml.safe_load(after)
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None
    if not isinstance(old or {}, dict) or new != {**(old or {}), KEY: value}:
        return None
    return after
