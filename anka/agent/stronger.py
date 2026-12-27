# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A stronger model that answers one hard decision, named by the user in their own settings.

It sees only the question the agent writes, never the conversation: the question must be
complete, as for research helpers. Each answer is paid for by the task and counted.
"""

from __future__ import annotations

from typing import Any, Dict

# Per request: a model that keeps asking would spend what the user agreed to once.
MAX_ASKS = 3
MAX_QUESTION_CHARS = 4_000
MAX_ANSWER_TOKENS = 2_048
STRONGER_SYSTEM = (
    "Another agent asks you one hard decision. You see only this question. Answer it "
    "directly, in a few sentences, and give the reason in one."
)
STRONGER_SPEC: Dict[str, Any] = {
    "name": "ask_stronger",
    "description": "Ask a stronger model one hard decision, for example which of two designs fits "
    "the request, or what a failing test really means. It knows nothing about this conversation, "
    "so put in the question everything it needs. It costs money: use it only when a wrong "
    "decision would cost more than the answer.",
    "parameters": {
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "One complete question, with the facts it depends on",
            }
        },
        "required": ["question"],
    },
}
