# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The screen's watch must not come between a run and the interface that shows it."""

from rich.console import Console

from anka.execution.autonomous import AutonomousExecutor


def test_a_view_set_later_receives_the_agents_events(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    seen = []

    class View:
        def notice(self, text):
            seen.append(text)

    executor = AutonomousExecutor(tmp_path, console=Console(quiet=True))
    executor.view = View()  # As `anka run --events` does.
    executor.watch.notice("hello")
    assert seen == ["hello"]
