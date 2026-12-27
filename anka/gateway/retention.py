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

from typing import Mapping, Optional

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


def label(provider: str, settings: Mapping[str, str]) -> str:
    """What the choice of a model says about the provider, in plain words for the user."""
    answer = stated(provider, settings)
    if answer == KEEPS:
        return "keeps your data (your setting)"
    if answer == DOES_NOT_KEEP:
        return "keeps no data (your setting)"
    return "unknown whether it keeps your data"
