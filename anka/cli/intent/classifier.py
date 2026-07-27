"""
Natural Language Intent Classifier & Command Router for Un-prefixed Prompts
"""

import re
from dataclasses import dataclass
from typing import List, Tuple, Optional


@dataclass
class IntentResult:
    command_group: str
    action: str
    target: str
    confidence: float


class NaturalLanguageIntentClassifier:
    """Classifies natural language prompts into executable CLI commands."""

    PATTERNS: List[Tuple[str, str, str, str]] = [
        (r"(?i)\b(fix|repair|solve|patch)\b.*\b(lint|error|bug|issue)s?\b", "fix", "code", "lint"),
        (r"(?i)\b(review|audit|check)\b.*\b(repo|code|project|workspace)?\b", "review", "workspace", "."),
        (r"(?i)\b(explain|understand|describe)\b.*\b(arch|architecture|code|module)?\b", "explain", "code", "architecture"),
        (r"(?i)\b(opt|optimize|speed up)\b.*\b(mem|memory|cpu|perf|performance)?\b", "refactor", "performance", "memory"),
        (r"(?i)\b(test|unit test|generate tests)\b", "generate", "tests", "unit"),
        (r"(?i)\b(bench|benchmark)\b", "benchmark", "suite", "swe_bench_lite"),
        (r"(?i)\b(status|health|doctor)\b", "doctor", "system", "check"),
    ]

    def classify(self, user_prompt: str) -> IntentResult:
        prompt_trimmed = user_prompt.strip()

        for pattern, grp, act, tgt in self.PATTERNS:
            if re.search(pattern, prompt_trimmed):
                return IntentResult(command_group=grp, action=act, target=tgt, confidence=0.92)

        # Default fallback: general task run
        return IntentResult(command_group="run", action="task", target=prompt_trimmed, confidence=0.75)
