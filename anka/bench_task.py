# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What a task of ``anka bench`` consists of."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass(frozen=True)
class BenchTask:
    """One project, one request, and how to tell whether it was done well."""

    name: str
    request: str
    files: Dict[str, str]
    # Added after the work; they decide.
    hidden: Dict[str, str] = field(default_factory=dict)
    # Files that must stay as they are.
    keep: List[str] = field(default_factory=list)
    # Broken versions of a file, which the model's own tests have to notice.
    mutants: List[Dict[str, str]] = field(default_factory=list)
    level: str = "basic"
    # A program without which the task makes no sense.
    needs: str = ""
