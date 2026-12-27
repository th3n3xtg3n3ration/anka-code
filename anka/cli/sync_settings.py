# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka sync FOLDER --settings`: the harmless settings meet those of the other computer too.

Only the settings that settings.HARMLESS lists go, and never a key, an address, a budget or a
right: a setting whose name holds a secret word is left out even if listed. Each difference is
shown before it is taken, and nothing is taken without the same yes as the notes and skills.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from pydantic import ValidationError

from anka.cli import settings as settings_module
from anka.cli.config.manager import AnkaCLIConfig
from anka.cli.language import t
from anka.workspace import config_root

REMOTE = ("settings", "harmless.json")
SCALARS = (str, int, float, bool)


def _flat(data: Dict[str, Any], prefix: str = "") -> Dict[str, Any]:
    found: Dict[str, Any] = {}
    for name, value in data.items():
        key = f"{prefix}{name}"
        if isinstance(value, dict):
            found.update(_flat(value, f"{key}."))
        else:
            found[key] = value
    return found


def allowed(key: str) -> bool:
    return key in settings_module.HARMLESS and not any(
        word in key.lower() for word in settings_module.SECRET_WORDS
    )


def local_values(config: Optional[Path] = None) -> Dict[str, Any]:
    """The harmless settings of this computer; a file that cannot be read gives none."""
    path = config or config_root() / "anka.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in _flat(data).items() if allowed(k) and isinstance(v, SCALARS)}


def remote_values(folder: Path) -> Optional[Dict[str, Any]]:
    """The harmless settings kept in the folder; None when the folder has none yet."""
    path = folder.joinpath(*REMOTE)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return {k: v for k, v in data.items() if allowed(str(k)) and isinstance(v, SCALARS)}


def plan(
    local: Dict[str, Any], remote: Optional[Dict[str, Any]]
) -> Tuple[List[str], Dict[str, Any]]:
    """The lines to show, and what would be taken on this computer from the folder."""
    if remote is None:
        return [
            t("Settings: {count} harmless values would be kept in the folder", count=len(local))
        ], {}
    taken: Dict[str, Any] = {}
    lines: List[str] = []
    for key in sorted(set(local) | set(remote)):
        if not allowed(key) or key not in remote or local.get(key) == remote[key]:
            continue
        if (
            key in local
        ):  # Shown before it is taken: the value here, then the value from the folder.
            lines.append(
                t("  take setting {key}: {old} -> {new}", key=key, old=local[key], new=remote[key])
            )
        else:
            lines.append(t("  take setting {key}: {new}", key=key, new=remote[key]))
        taken[key] = remote[key]
    return lines, taken


def take(taken: Dict[str, Any], config: Optional[Path] = None) -> None:
    """Write the taken values into this computer's settings file, which must still be valid."""
    path = config or config_root() / "anka.yaml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise settings_module.SettingsError(t("The settings file cannot be read.")) from exc
    raw = dict(raw or {})
    for key, value in taken.items():
        if not allowed(key):
            continue
        raw = settings_module._with(raw, key.split("."), value)
    try:
        AnkaCLIConfig.model_validate(raw)
    except ValidationError as exc:
        raise settings_module.SettingsError(t("The taken settings are not valid here.")) from exc
    settings_module.write_text(path, yaml.safe_dump(raw, allow_unicode=True, sort_keys=True))


def keep(folder: Path, values: Dict[str, Any]) -> None:
    """Keep the harmless settings in the folder, as the other computer reads them."""
    path = folder.joinpath(*REMOTE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(values, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def run(
    folder_text: str, yes: bool, base: Optional[Path] = None, accept_unknown: bool = False
) -> Tuple[List[str], bool]:
    """The notes and skills as `anka sync` does, then the harmless settings; the same yes covers both."""
    from anka.cli import sync

    lines, applied = sync.run(folder_text, yes, base, accept_unknown)
    folder = Path(folder_text).expanduser().resolve()
    status, _reason = sync.privacy(folder)
    if status == "unknown" and not accept_unknown:
        return lines, applied  # The same refusal as for the notes and skills.
    local = local_values(None if base is None else base / "anka.yaml")
    remote = remote_values(folder)
    shown, taken = plan(local, remote)
    if not shown:
        return lines, applied
    lines.append(t("Settings"))
    lines += [f"  {line}" if not line.startswith("  ") else line for line in shown]
    if not yes:
        lines.append(t("Run anka sync {folder} --settings --yes to do this.", folder=folder_text))
        return lines, applied
    if taken:
        take(taken, None if base is None else base / "anka.yaml")
    if remote is None or taken:
        keep(folder, local)
    return lines, True
