# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Keeps the chosen local model loaded, so that the first answer starts at once.

Only a model on this computer is loaded, and only when the user switched it on. Loading
sends no prompt, so it costs no tokens and no money.
"""

from __future__ import annotations

import threading
from typing import Any, Optional

from anka.models.adapters.local_ollama import load_model


def start(enabled: bool, model: str, provider: str, host: str) -> Optional[threading.Thread]:
    """Load the model in a background thread; nothing is sent when it is off or not local."""
    if not enabled or provider != "ollama" or not model:
        return None
    thread = threading.Thread(target=load_model, args=(model, host), name="anka-warm", daemon=True)
    thread.start()
    return thread


def start_for(enabled: bool, model: str, gateway: Any, creds: Any) -> Optional[threading.Thread]:
    """The same, for the model a console session uses."""
    return start(enabled, model, gateway.resolve_provider_for_model(model), creds.ollama_host)
