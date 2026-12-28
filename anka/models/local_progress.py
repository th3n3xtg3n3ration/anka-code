# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What a model on this computer is doing, as its server tells it: for the status line.

Ollama says which models are loaded (/api/ps) and streams its text as it goes; both are asked,
nothing is guessed. The time an answer may take comes only from this computer's own earlier
answers of the same model. Nothing is sent to any host but the local server.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional
from urllib.request import Request, urlopen

from anka.cli.language import t
from anka.workspace import atomic_write, config_root

# The first line of reading shows from SHOW_SECONDS; the one honest line comes at SLOW_SECONDS.
SHOW_SECONDS = 3.0
SLOW_SECONDS = 20.0
KEEP_TIMES = 5


def _times_path() -> Path:
    return config_root() / "local_times.json"


def loaded(host: str, model: str, timeout: float = 2.0) -> Optional[bool]:
    """Whether the server has this model in memory; None when the server does not answer."""
    wanted = model if ":" in model else model + ":latest"
    try:
        request = Request(f"{host.rstrip('/')}/api/ps")
        with urlopen(request, timeout=timeout) as reply:  # Only the local server is asked.
            listed = json.loads(reply.read().decode("utf-8")).get("models", [])
    except (OSError, ValueError, TypeError):
        return None
    return any(str(item.get("model") or item.get("name")) in (model, wanted) for item in listed)


def remember(model: str, seconds: float) -> None:
    """Keep how long an answer of this model took, so that a later wait can say so."""
    path = _times_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    times = [float(x) for x in data.get(model, []) if isinstance(x, (int, float))]
    data[model] = (times + [round(seconds, 1)])[-KEEP_TIMES:]
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(data, indent=2).encode("utf-8"))


def earlier(model: str) -> Optional[float]:
    """The average seconds of this model's earlier answers on this computer, if there are any."""
    try:
        data = json.loads(_times_path().read_text(encoding="utf-8"))
        times: List[float] = [float(x) for x in data.get(model, [])]
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return sum(times) / len(times) if times else None


def line(model: str, waited: float, pieces: int, host: str) -> str:
    """The status text for a local model that has been working for ``waited`` seconds.

    ``pieces`` counts the text parts the server has streamed so far. Empty while the wait is short.
    """
    shown = model.removesuffix(":latest")  # The short name; the full one is in the settings.
    if pieces:
        return t("{model} is writing: {pieces} parts so far", model=shown, pieces=pieces)
    if waited < SHOW_SECONDS:
        return ""
    if waited < SLOW_SECONDS:
        if loaded(host, model) is False:
            return t("{model} is loading into memory", model=shown)
        return t("{model} is reading your request", model=shown)
    usual = earlier(model)
    tail = (
        t("Earlier answers took about {seconds} s.", seconds=int(usual))
        if usual
        else t("No earlier answer is known yet.")
    )
    return t(
        "{model} runs on this computer and can be slow. {tail}",  # The status line adds "esc stops".
        model=shown,
        tail=tail,
    )
