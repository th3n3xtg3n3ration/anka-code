# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The models `/model` offers, for people and for scripts: `anka models` or `anka models --json`.

The same sources as the console: providers with a saved key, the servers of the settings file and
the local Ollama models. Nothing is asked of a provider over the network; only a local server is.
"""

from __future__ import annotations

import json
from typing import Dict, List

from anka.cli.credentials import CredentialManager
from anka.gateway.router import AIGateway, endpoint_models, load_endpoints
from anka.models.adapters.local_ollama import list_local_models


def entries(credentials: CredentialManager) -> List[Dict[str, str]]:
    """Each model as {id, provider, source}; source is provider, server or local."""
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


def as_lines(found: List[Dict[str, str]]) -> List[str]:
    return [f"{item['id']}  {item['provider']}, {item['source']}" for item in found]
