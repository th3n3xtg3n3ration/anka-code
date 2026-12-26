# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests of a task that comes through a pipe."""

import importlib

import pytest
from typer.testing import CliRunner

main = importlib.import_module("anka.cli.main")


@pytest.fixture
def asked(monkeypatch, tmp_path):
    seen = []

    async def execute(self, task, **options):
        seen.append((task, self.continues, options["follow_up"]))
        return True

    monkeypatch.setattr(main.AutonomousExecutor, "execute_autonomous_task", execute)
    monkeypatch.chdir(tmp_path)
    return seen


def test_a_dash_reads_the_task_from_a_pipe(asked):
    options = ["run", "--continue", "--task", "ab", "--", "-"]
    result = CliRunner().invoke(main.app, options, input="ş" * 100_000 + "\n")
    assert result.exit_code == 0, result.output
    assert asked == [("ş" * 100_000, "ab", True)]
    assert 1_000 < result.output.count("ş") < 3_000  # The start of it: all took over a minute.


@pytest.mark.parametrize("options, text", [(["-"], " \n"), (["-", "--stdin"], "x")])
def test_an_empty_or_doubtful_pipe_is_refused(asked, options, text):
    assert CliRunner().invoke(main.app, ["run", *options], input=text).exit_code == 2
    assert asked == []
