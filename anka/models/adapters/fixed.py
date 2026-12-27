# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A model that gives its replies from a file, in order: for tests and scripts, with no network.

The file is a JSON list. Each item is a text reply, or an object with "text" and "calls", where each
call is {"name": ..., "arguments": {...}}. When the replies are used up the request fails; it is
never answered by another model, because a fixed test must not spend money.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from anka.models.adapters.chat_format import tool_call
from anka.models.adapters.http import ProviderError
from anka.models.base import ModelAdapter, ModelCapabilities, ModelResponse
from anka.protocols.messages import AnkaMessage

PREFIX = "fixed:"
MAX_BYTES = 1_000_000
MAX_REPLIES = 1_000
Reply = Tuple[str, List[Dict[str, Any]]]


class FixedRepliesError(ValueError):
    """The file of replies is not in the form described above."""


def load(path: Path) -> List[Reply]:
    try:
        if path.stat().st_size > MAX_BYTES:
            raise FixedRepliesError(f"{path} is larger than {MAX_BYTES} bytes")
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FixedRepliesError(f"{path} cannot be read: {' '.join(str(exc).split())}") from exc
    if not isinstance(data, list) or len(data) > MAX_REPLIES:
        raise FixedRepliesError(f"{path} must be a list of at most {MAX_REPLIES} replies")
    return [_reply(item, path) for item in data]


def _reply(item: Any, path: Path) -> Reply:
    if isinstance(item, str):
        return item, []
    if not isinstance(item, dict) or set(item) - {"text", "calls"}:
        raise FixedRepliesError(f"{path}: a reply is a text, or {{text, calls}} and nothing else")
    text = item.get("text", "")
    calls = item.get("calls", [])
    if not isinstance(text, str) or not isinstance(calls, list):
        raise FixedRepliesError(f"{path}: text is a string and calls a list")
    parsed: List[Dict[str, Any]] = []
    for call in calls:
        if not isinstance(call, dict) or set(call) != {"name", "arguments"}:
            raise FixedRepliesError(f"{path}: a call has a name and arguments, and nothing else")
        if not isinstance(call["name"], str) or not isinstance(call["arguments"], dict):
            raise FixedRepliesError(f"{path}: a call's name is text and its arguments an object")
        parsed.append({"name": call["name"], "arguments": call["arguments"]})
    return text, parsed


class FixedAdapter(ModelAdapter):
    """Answers each request with the next reply of the file."""

    def __init__(self, path: Path) -> None:
        super().__init__(model_name=f"{PREFIX}{path.name}")
        self.replies = load(path)
        self.position = 0

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            max_context_window=200_000,
            max_output_tokens=8_192,
            supports_tools=True,
            input_cost_per_1m=0.0,
            output_cost_per_1m=0.0,
            speed_tier="fast",
            reasoning_score=0.5,
        )

    async def complete(
        self,
        messages: List[AnkaMessage],
        system_prompt: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        timeout_seconds: float = 60.0,
    ) -> ModelResponse:
        if self.position >= len(self.replies):
            raise ProviderError("the fixed replies are used up", retryable=False)
        text, calls = self.replies[self.position]
        self.position += 1
        made = [tool_call(call["name"], call["arguments"]) for call in calls]
        return ModelResponse(
            content=text,
            tokens_input=0,
            tokens_output=0,
            cost_usd=0.0,
            model_name=self.model_name,
            finish_reason="tool_calls" if made else "stop",
            tool_calls=made,
            cost_known=True,
        )
