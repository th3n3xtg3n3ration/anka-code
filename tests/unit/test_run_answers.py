# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka run --events --answers`: a question is answered by a JSON line on standard input."""

import asyncio
import importlib
import io
import sys

from typer.testing import CliRunner

from tests.plain_output import unstyle

cli_main = importlib.import_module("anka.cli.main")


def test_answers_needs_events():
    result = CliRunner().invoke(cli_main.app, ["run", "--answers", "--", "say hi"])
    assert result.exit_code != 0
    assert "--answers needs --events" in " ".join(unstyle(result.output).split())


def test_answers_cannot_read_the_task_from_standard_input_too():
    result = CliRunner().invoke(cli_main.app, ["run", "--events", "--answers", "-"])
    assert result.exit_code != 0
    assert "standard input" in " ".join(unstyle(result.output).split())


def test_an_answer_line_is_read_and_other_lines_are_skipped(monkeypatch):
    lines = io.StringIO('not json\n{"type": "other"}\n{"type": "answer", "text": "y"}\n')
    monkeypatch.setattr(sys, "stdin", lines)
    assert asyncio.run(cli_main._answer_from_pipe()) == "y"


def test_a_closed_standard_input_says_no(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    assert asyncio.run(cli_main._answer_from_pipe()) == ""
