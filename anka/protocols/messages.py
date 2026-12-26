# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Message values passed to model adapters."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict


class MessageRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass
class AnkaMessage:
    """One role-tagged message for a provider request."""

    role: MessageRole
    content: str
    metadata: Dict[str, Any] = field(default_factory=dict)
