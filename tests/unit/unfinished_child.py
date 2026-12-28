# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A console-like run that blocks at one point, so that the test can kill it while it works.

Usage: unfinished_child.py PROJECT WHERE MARKER. WHERE is "before" (before the first model call),
"tool" (in the middle of a tool) or "edit" (after an approved edit). It writes the session id to
MARKER when it has reached that point, then waits until it is killed.
"""

import asyncio
import sys
import time
from pathlib import Path

from anka.agent import Agent
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import GOOD_EDIT, YES, Recorder


def wait_here(agent, marker, where):
    Path(marker).write_text(
        f"{where}\n{agent.sessions.get_or_create_session().session_id}", encoding="utf-8"
    )
    while True:  # Killed by the test; never returns.
        time.sleep(0.1)


def main() -> None:
    project, where, marker = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    holder = {}

    def blocked(_request):
        wait_here(holder["agent"], marker, where)

    if where == "before":
        replies = [blocked]
    elif where == "tool":
        replies = [call("read_file", path="cart.py")]
    else:
        replies = [GOOD_EDIT, blocked]
    gateway = ScriptedGateway(*replies)
    agent = Agent(gateway, project, Recorder(answers=[YES]))
    holder["agent"] = agent
    if where == "tool":
        original = agent.toolbox.call

        async def hang(call_, turn):
            wait_here(agent, marker, where)
            return await original(call_, turn)

        agent.toolbox.call = hang
    asyncio.run(agent.run("fix the total", model=MODEL))


if __name__ == "__main__":
    main()
