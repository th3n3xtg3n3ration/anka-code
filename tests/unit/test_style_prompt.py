# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A reply style reaches the system prompt last, and /style changes it at once."""

from anka.agent import styles
from anka.cli.config.manager import ConfigManager
from tests.scripted import ScriptedGateway
from tests.unit.test_console import console_shell  # noqa: F401


def test_the_style_is_the_last_part_of_the_system_prompt(console_shell):  # noqa: F811
    console_shell.run("/style short")
    gateway = ScriptedGateway("Done.")
    console_shell.agent.gateway = gateway
    console_shell.run("hello")
    prompt = gateway.requests[0].system_prompt
    assert prompt.endswith(styles.block("short"))
    assert "style: short" in ConfigManager().global_config_path.read_text()


def test_off_takes_the_style_out_again(console_shell):  # noqa: F811
    console_shell.run("/style teach")
    console_shell.run("/style off")
    gateway = ScriptedGateway("Done.")
    console_shell.agent.gateway = gateway
    console_shell.run("hello")
    assert styles.FRAME not in gateway.requests[0].system_prompt
