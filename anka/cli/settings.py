# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/config KEY VALUE and `anka config set`: change one value of the user's own settings file.

Only the user's file in the Anka folder is written, never the project's. A value is checked by the
same schema that loads the file, and the file is written only when it passes. Keys that hold keys,
passwords or server headers are not written here. A setting that weakens a guard is asked about
first, with a plain sentence of what it allows.
"""

from __future__ import annotations

import difflib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml
from pydantic import BaseModel, ValidationError

from anka.cli.config.manager import AnkaCLIConfig, ConfigError
from anka.cli.language import t

# Settings that hold a secret or a server's headers: they stay in the file, edited by hand.
SECRET_WORDS = ("key", "token", "password", "secret")
BY_HAND = ("endpoints", "mcp_servers")
# Settings that weaken a guard, with the plain sentence that is shown before they change.
WEAKENS = {
    "sandbox.allowed_hosts": "Commands that use the network may then reach: {value}, on port 443 only.",
    "sandbox.unattended": "Unattended runs may then use those hosts; nobody is there to see what they reach.",
    "unattended.mcp_servers": "Unattended runs may then use these MCP servers without a question: {value}.",
}
# Settings whose values are commands that Anka runs itself, with the sentence shown before a change.
RUNS_COMMANDS = {"hooks", "lsp", "format", "lint"}
RUNS_QUESTION = "Anka will run these commands itself from now on: {value}."
NOT_SET = "(not set)"


class SettingsError(RuntimeError):
    """A change that is not made, with the reason in plain words."""


@dataclass(frozen=True)
class Change:
    key: str
    old: str
    new: str
    question: str  # Empty, or the sentence to ask before the change is made.


def leaves(model: type = AnkaCLIConfig, prefix: str = "") -> List[str]:
    """Every setting name, such as budget.max_usd_per_task; a dict or list is one setting."""
    names: List[str] = []
    for name, field in model.model_fields.items():
        annotation = field.annotation
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            names += leaves(annotation, f"{prefix}{name}.")
        else:
            names.append(f"{prefix}{name}")
    return names


def nearest(key: str) -> List[str]:
    return difflib.get_close_matches(key, leaves(), n=3, cutoff=0.5)


def parse(text: str) -> Any:
    """A value as YAML reads it: true, 2.5, off, [a, b]; text stays text."""
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise SettingsError(t("This value cannot be read: {text}", text=text)) from exc


def current(config: AnkaCLIConfig, key: str) -> str:
    """The value a setting has now, as the console shows it."""
    value: Any = config.model_dump()
    for part in key.split("."):
        if not isinstance(value, dict) or part not in value:
            return NOT_SET
        value = value[part]
    return NOT_SET if value is None else shown(value)


def shown(value: Any) -> str:
    """A value on one line, as YAML writes it; the end marker of a scalar is not part of it."""
    text = yaml.safe_dump(value, default_flow_style=True, allow_unicode=True)
    return " ".join(line for line in text.splitlines() if line != "...").strip()


def check_key(key: str) -> None:
    if key not in leaves():
        names = nearest(key)
        if names:
            raise SettingsError(
                t("Unknown setting {key}. Did you mean: {names}?", key=key, names=", ".join(names))
            )
        raise SettingsError(t("Unknown setting {key}.", key=key))
    if key.split(".")[0] in BY_HAND:
        raise SettingsError(
            t(
                "{key} is written by hand in {file}: it may hold keys or headers.",
                key=key,
                file="anka.yaml",
            )
        )
    if any(word in key.lower() for word in SECRET_WORDS):
        raise SettingsError(t("A key or a password is not written with /config."))


def plan(path: Path, key: str, text: str) -> Tuple[Change, Dict[str, Any], Dict[str, Any]]:
    """Check a change; return it, the file as it was, and the whole new file. Nothing is written."""
    check_key(key)
    value = parse(text)
    raw = _read(path)
    if raw is None:
        raise SettingsError(
            t(
                "{file} has comments: /config would write it again without them. Change it by hand.",
                file=str(path),
            )
        )
    updated = _with(raw, key.split("."), value)
    try:
        AnkaCLIConfig.model_validate(updated)
    except ValidationError as exc:
        problems = [error for error in exc.errors() if _under(error, key)]
        message = "; ".join(f"{error['msg']}" for error in (problems or exc.errors()))
        raise SettingsError(
            t("The value is not valid for {key}: {problem}", key=key, problem=message)
        ) from exc
    old = current(AnkaCLIConfig.model_validate(raw), key)
    new = shown(value)
    if key in WEAKENS:
        question = t(WEAKENS[key], value=new)
    elif key.split(".")[0] in RUNS_COMMANDS:
        question = t(RUNS_QUESTION, value=new)
    else:
        question = ""
    return Change(key, old, new, question), raw, updated


def write(path: Path, updated: Dict[str, Any]) -> None:
    """Write the file at once: a whole new file replaces the old one, or the old one stays."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".anka-", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        yaml.safe_dump(updated, stream, sort_keys=False, allow_unicode=True)
    os.replace(temporary, path)


def _read(path: Path) -> Optional[Dict[str, Any]]:
    """The file as a dictionary; None when it has comments, which a rewrite would lose."""
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    if any(line.lstrip().startswith("#") for line in text.splitlines()) or " #" in text:
        return None
    try:
        raw = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path} cannot be read: {' '.join(str(exc).split())}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} must contain settings such as budget:")
    return raw


def _with(raw: Dict[str, Any], parts: List[str], value: Any) -> Dict[str, Any]:
    updated = dict(raw)
    node = updated
    for part in parts[:-1]:
        child = node.get(part)
        node[part] = dict(child) if isinstance(child, dict) else {}
        node = node[part]
    node[parts[-1]] = value
    return updated


def _under(error: Dict[str, Any], key: str) -> bool:
    location = ".".join(str(part) for part in error.get("loc", ()))
    return location == key or location.startswith(key + ".") or key.startswith(location)
