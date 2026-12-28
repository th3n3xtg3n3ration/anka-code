# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The person's words for a running part reach its next model call, once, as an instruction."""

import asyncio
from dataclasses import dataclass, field
from typing import Any, List

from anka.agent.steering import NOTE, SteeredGateway, Steering
from anka.protocols.messages import AnkaMessage, MessageRole


@dataclass
class Request:
    prompt: str = ""
    messages: List[AnkaMessage] = field(default_factory=list)


class Recorder:
    model_name = "recorder"

    def __init__(self) -> None:
        self.seen: List[Request] = []

    async def execute_request(self, request: Any) -> str:
        self.seen.append(request)
        return "ok"

    def context_window(self, _model: str) -> int:
        return 100


def test_words_are_given_once_and_only_to_the_part_they_are_for():
    steering = Steering()
    steering.add(2, "use a table")
    assert steering.waiting(2) and not steering.waiting(1)
    assert steering.take(1) == []
    assert steering.take(2) == ["use a table"]
    assert steering.take(2) == []


def test_the_next_request_carries_the_words_as_the_persons_message():
    steering, recorder = Steering(), Recorder()
    gateway = SteeredGateway(recorder, lambda: steering.take(2))
    steering.add(2, "use a table")
    request = Request(messages=[AnkaMessage(MessageRole.USER, "do it")])
    asyncio.run(gateway.execute_request(request))
    sent = recorder.seen[0]
    assert len(sent.messages) == 2 and sent.messages[0].content == "do it"
    assert NOTE.strip() in sent.messages[1].content and "use a table" in sent.messages[1].content
    assert request.messages == [AnkaMessage(MessageRole.USER, "do it")]  # The original is kept.


def test_later_requests_still_carry_the_words_and_never_split_a_call_from_its_result():
    steering, recorder = Steering(), Recorder()
    gateway = SteeredGateway(recorder, lambda: steering.take(2))
    ask, reply = AnkaMessage(MessageRole.USER, "do it"), AnkaMessage(MessageRole.ASSISTANT, "call")
    result = AnkaMessage(MessageRole.TOOL, "result")
    steering.add(2, "use a table")
    asyncio.run(gateway.execute_request(Request(messages=[ask])))
    asyncio.run(gateway.execute_request(Request(messages=[ask, reply, result])))
    later = recorder.seen[1].messages
    assert [m.role for m in later][1:] == [
        MessageRole.USER,
        MessageRole.ASSISTANT,
        MessageRole.TOOL,
    ]
    assert "use a table" in later[1].content
    asyncio.run(gateway.execute_request(Request(messages=[reply, result])))  # Shortened since.
    roles = [m.role for m in recorder.seen[2].messages]
    assert roles.index(MessageRole.TOOL) == roles.index(MessageRole.ASSISTANT) + 1


def test_a_prompt_only_request_gets_the_words_in_its_prompt():
    steering, recorder = Steering(), Recorder()
    steering.add(1, "keep the names")
    gateway = SteeredGateway(recorder, lambda: steering.take(1))
    asyncio.run(gateway.execute_request(Request(prompt="work")))
    assert (
        recorder.seen[0].prompt.startswith("work") and "keep the names" in recorder.seen[0].prompt
    )


def test_other_attributes_are_the_gateways_own():
    gateway = SteeredGateway(Recorder(), lambda: [])
    assert gateway.model_name == "recorder" and gateway.context_window("x") == 100
