# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The models `/model` offers, for people and for scripts: `anka models` or `anka models --json`.

The same sources as the console: providers with a saved key, the servers of the settings file and
the local Ollama models. Nothing is asked of a provider over the network; only a local server is.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from anka.cli.credentials import CredentialManager
from anka.gateway import free
from anka.gateway.router import (
    FREE_MODEL,
    AIGateway,
    endpoint_models,
    load_endpoints,
    resolve_default_model,
)
from anka.models.adapters.local_ollama import list_local_models


def entries(credentials: CredentialManager) -> List[Dict[str, Any]]:
    """Each model as {id, provider, source, default, free}; source is provider, server or local.

    "default" marks the model a request uses when none is chosen; "free" marks the free sources.
    """
    default = resolve_default_model(credentials.load_credentials())
    found = _sourced(credentials)
    for item in found:
        item["default"] = item["id"] == default
        item["free"] = item["id"] == FREE_MODEL or free.model_of(item["id"]) is not None
    return found


def _sourced(credentials: CredentialManager) -> List[Dict[str, Any]]:
    configured = set(credentials.list_configured_providers()) - {"ollama"}
    found = [
        {"id": model, "provider": provider, "source": "provider"}
        for model, provider in AIGateway.SUPPORTED_MODELS.items()
        if provider in configured
    ]
    for item in endpoint_models(load_endpoints()):
        found.append({"id": item, "provider": item.partition("/")[0], "source": "server"})
    host = credentials.load_credentials().ollama_host
    found += [
        {"id": model, "provider": "ollama", "source": "local"} for model in list_local_models(host)
    ]
    return found


def as_json(found: List[Dict[str, str]]) -> str:
    return json.dumps({"models": found}, ensure_ascii=False, indent=2)


def as_lines(found: List[Dict[str, Any]]) -> List[str]:
    """One model per line: "*" before the default, and "free" after the free ones."""
    lines = []
    for item in found:
        mark = "*" if item.get("default") else " "
        extra = ", free" if item.get("free") else ""
        lines.append(f"{mark} {item['id']}  {item['provider']}, {item['source']}{extra}")
    return lines
