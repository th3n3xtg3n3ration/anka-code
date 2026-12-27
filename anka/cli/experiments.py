# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Parts still being tried: listed with their switch, which is off until the user turns it on.

The switches are the fields of ExperimentsConfig, so `/config experiments.NAME on` and the settings
file take the same names, and a misspelt one is refused with the nearest name.
"""

from __future__ import annotations

from typing import List, Tuple

from anka.cli.config.manager import AnkaCLIConfig, ExperimentsConfig


def rows(config: AnkaCLIConfig) -> List[Tuple[str, bool, str]]:
    """Each experiment: its name, whether it is on, and what it is."""
    return [
        (name, bool(getattr(config.experiments, name)), field.description or "")
        for name, field in ExperimentsConfig.model_fields.items()
    ]


def enabled(config: AnkaCLIConfig, name: str) -> bool:
    """Whether a part is switched on; an unknown name is off, never a crash."""
    return name in ExperimentsConfig.model_fields and bool(getattr(config.experiments, name))
