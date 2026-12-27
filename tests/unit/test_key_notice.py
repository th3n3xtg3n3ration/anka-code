# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A key typed in a request is named before a hosted model gets it; nothing else changes."""

from tests.unit.test_agent import make, project  # noqa: F401

KEY = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"  # Made up for the test; not a real key.


def notices(events):
    return events.notes


async def test_a_key_in_a_request_to_a_hosted_model_is_named_before_it_is_sent(project):  # noqa: F811 - the fixture from test_agent
    agent, gateway, events = make(project, "Done.")
    await agent.run(f"Use this key {KEY} to call the API", model="openrouter/free")
    assert any("looks like a key" in text for text in notices(events))
    assert (
        KEY in gateway.requests[0].messages[-1].content
    )  # Sent as written; only the notice is new.


async def test_a_key_for_a_local_model_is_not_named(project):  # noqa: F811 - the fixture from test_agent
    agent, _gateway, events = make(project, "Done.")
    await agent.run(f"Use this key {KEY} here", model="llama3.2:latest")
    assert not any("looks like a key" in text for text in notices(events))


async def test_a_request_without_a_key_gets_no_notice(project):  # noqa: F811 - the fixture from test_agent
    agent, _gateway, events = make(project, "Done.")
    await agent.run("Explain the cart file", model="openrouter/free")
    assert not any("looks like a key" in text for text in notices(events))
