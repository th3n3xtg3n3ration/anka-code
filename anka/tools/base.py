# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka Tool Subsystem - Base Definitions & Schema
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class ToolResult:
    success: bool
    output: str
    error: Optional[str] = None
    execution_time_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


class BaseTool(ABC):
    """Abstract base class for all tools."""

    def __init__(self, name: str, description: str) -> None:
        self.name = name
        self.description = description

    @abstractmethod
    def schema(self) -> Dict[str, Any]:
        """Return JSON Schema for tool input arguments."""
        pass

    @abstractmethod
    async def execute(self, **kwargs: Any) -> ToolResult:
        """Execute tool logic asynchronously."""
        pass
