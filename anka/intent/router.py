"""
Anka Intent Subsystem - LLM-Based Intent Classifier & Task Planner
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional

from anka.gateway import AIGateway


class IntentCategory(Enum):
    CHAT = "CHAT"
    CODING = "CODING"
    SYSTEM = "SYSTEM"


@dataclass
class IntentDecision:
    """Decision object containing classified category, confidence, and target task."""

    category: IntentCategory
    target: str
    confidence: float = 0.95
    requires_tools: bool = False
    proposed_actions: List[str] = field(default_factory=list)


class IntentRouter:
    """Structured Intent Classifier routing user prompts into CHAT, CODING, or SYSTEM modes."""

    def __init__(self, gateway: Optional[AIGateway] = None) -> None:
        self.gateway = gateway or AIGateway()

    async def classify_intent(self, user_prompt: str) -> IntentDecision:
        """Classify user prompt and determine if tool execution is required."""
        p = user_prompt.strip().lower()

        # System Slash Commands
        if p.startswith("/"):
            return IntentDecision(
                category=IntentCategory.SYSTEM,
                target=p,
                confidence=1.0,
                requires_tools=False,
            )

        # Coding & Autonomous Workspace Execution Keywords
        coding_triggers = [
            "yap",
            "oluştur",
            "create",
            "build",
            "refactor",
            "fix",
            "dizin",
            "mkdir",
            "yaz",
            "kod",
            "generate",
            "test",
            "ekle",
            "dosya",
            "file",
            "dir",
            "project",
        ]

        for trigger in coding_triggers:
            if trigger in p:
                return IntentDecision(
                    category=IntentCategory.CODING,
                    target=user_prompt,
                    confidence=0.95,
                    requires_tools=True,
                    proposed_actions=["Index Workspace", "Execute File Operations", "Apply Patch"],
                )

        return IntentDecision(
            category=IntentCategory.CHAT,
            target=user_prompt,
            confidence=0.90,
            requires_tools=False,
        )
