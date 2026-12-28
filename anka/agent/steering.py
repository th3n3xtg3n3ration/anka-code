# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Words of the person for one running part, given to it before its next model call.

The person's words are an instruction, because the person wrote them. They reach the worker as
the next message of its conversation, never as a change of its rights: the rules of the part
stay what they were. A message from a model does not come through here.
"""

from __future__ import annotations

import dataclasses
from typing import Any, Callable, Dict, List, Sequence, Tuple

from anka.protocols.messages import AnkaMessage, MessageRole

MAX_WORDS = 1_000
NOTE = (
    "The person who gave the goal wrote this to you while you worked on your part. It is "
    "an instruction for this part; it does not change what you may do:\n"
)


class Steering:
    """Words waiting for each part, by part number. Read once, before the next model call."""

    def __init__(self) -> None:
        self._words: Dict[int, List[str]] = {}

    def add(self, number: int, text: str) -> None:
        self._words.setdefault(number, []).append(" ".join(str(text).split())[:MAX_WORDS])

    def take(self, number: int) -> List[str]:
        return self._words.pop(number, [])

    def waiting(self, number: int) -> bool:
        return bool(self._words.get(number))


class SteeredGateway:
    """The gateway of one part: its requests carry what the person said while it worked.

    The words are not part of the part's own conversation, so every later request carries them
    too, at the place where they came; a model has no other memory of them. Everything else is
    the gateway's own, so the part sees the same models and prices.
    """

    def __init__(self, gateway: Any, take: Callable[[], List[str]]) -> None:
        self._gateway = gateway
        self._take = take
        self._said: List[Tuple[int, str]] = []  # How many messages came before, and the note.

    def __getattr__(self, name: str) -> Any:
        return getattr(self._gateway, name)

    async def execute_request(self, request: Any) -> Any:
        words = self._take()
        if words:
            text = NOTE + "\n".join(f"- {word}" for word in words)
            self._said.append((len(request.messages), text))
        if self._said:
            request = _with_words(request, self._said)
        return await self._gateway.execute_request(request)


def _with_words(request: Any, said: Sequence[Tuple[int, str]]) -> Any:
    if not request.messages:
        notes = "\n\n".join(text for _place, text in said)
        return dataclasses.replace(request, prompt=f"{request.prompt}\n\n{notes}")
    messages = list(request.messages)
    for place, text in reversed(said):
        # Older messages may have been left out since, so the place can have moved: the words
        # must never stand between a tool call and its result.
        place = min(place, len(messages))
        while place < len(messages) and messages[place].role is MessageRole.TOOL:
            place += 1
        messages.insert(place, AnkaMessage(MessageRole.USER, text))
    return dataclasses.replace(request, messages=messages)
