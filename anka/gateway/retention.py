# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Whether a hosted model's provider keeps what is sent to it: shown with each choice of model.

Anka does not know this for sure, so the answer comes from the user's own settings: each provider
is "keeps" or "does_not_keep" there, as the provider's own terms say. Without one, the answer is
"unknown", and with the setting "no_data_kept" an unknown provider is not offered. The shipped
table is empty until its facts are checked against the providers' own pages. Local models never
need this: nothing leaves the computer for them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple

import yaml

KEEPS = "keeps"
DOES_NOT_KEEP = "does_not_keep"
# The facts shipped with Anka, provider name to KEEPS or DOES_NOT_KEEP. Empty: none is checked yet.
SHIPPED: Mapping[str, str] = {}
# Local providers keep nothing on a server of someone else.
LOCAL = {"ollama"}


def stated(
    provider: str, settings: Mapping[str, str], shipped: Optional[Mapping[str, str]] = None
) -> str:
    """ "keeps", "does_not_keep", or "" when nobody has said."""
    if provider in settings:
        return settings[provider]
    return (SHIPPED if shipped is None else shipped).get(provider, "")


def allowed(provider: str, hosted: str, settings: Mapping[str, str]) -> bool:
    """Whether the setting lets this provider's models be chosen."""
    if hosted != "no_data_kept" or provider in LOCAL:
        return True
    return stated(provider, settings) == DOES_NOT_KEEP


def from_file(path: Path) -> Tuple[str, Dict[str, str]]:
    """The user's own choice, read from the user's settings file alone; a project's file says nothing.

    A file that cannot be read gives "no_data_kept": when the choice cannot be seen, nothing is
    sent to a provider that may keep it.
    """
    try:
        if not path.exists():
            return "any", {}
        parsed = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return "no_data_kept", {}
    privacy = parsed.get("privacy") if isinstance(parsed, dict) else None
    if not isinstance(privacy, dict):
        return "any", {}
    hosted = privacy.get("hosted", "any")
    if hosted not in ("any", "no_data_kept"):
        hosted = "no_data_kept"  # Something not understood is treated as the stricter choice.
    providers = privacy.get("providers") or {}
    if not isinstance(providers, dict):
        providers = {}
    return hosted, {
        str(name): str(answer)
        for name, answer in providers.items()
        if answer in (KEEPS, DOES_NOT_KEEP)
    }


def label(provider: str, settings: Mapping[str, str]) -> str:
    """What the choice of a model says about the provider, in plain words for the user."""
    answer = stated(provider, settings)
    if answer == KEEPS:
        return "keeps your data (your setting)"
    if answer == DOES_NOT_KEEP:
        return "keeps no data (your setting)"
    return "unknown whether it keeps your data"
